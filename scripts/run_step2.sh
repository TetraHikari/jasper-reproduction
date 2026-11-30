#!/usr/bin/env bash
# Step 2 end-to-end (tasks 1-6). Prereq: scripts/setup.sh with LOAD_CH=1 (cluster up, DB `ch` loaded).
# Re-runnable. Total ~45-60 min on 8 vCPU (advisor ~2 min/run, builds ~2 min, benchmark ~35 min).
set -euo pipefail
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; W=~/Jasper/dev/workload; P=$R/jasper_repro
source ~/venv/bin/activate
export PYTHONPATH=~/Jasper/dev
M="mysql -h 127.0.0.1 -P 4000 -u root"
mkdir -p $R/results/step2 $R/layouts $R/logs $R/sql

# Task 1: shift dates of `ch` into the authors' window (only if not yet done)
if [ "$($M -N -e "SELECT MAX(o_entry_d) > '2025-01-01' FROM ch.orders")" = "1" ]; then
  python $P/date_fix.py ch | tee $R/logs/date_fix.log
fi

# Task 3: full MCTS search with the UNMODIFIED upstream advisor.py (6000 iterations, max_depth 25)
if [ ! -f $R/results/best_advisor_0717_6000.txt ] || [ "${RERUN_ADVISOR:-0}" = "1" ]; then
  bash "$R/scripts/run_advisor_full.sh"
  [ "${ADVISOR_REPEATS:-1}" = "1" ] && bash "$R/scripts/run_advisor_repeats.sh"     # 2 more runs -> stability check
fi
cat $R/results/advisor_full.time

# Task 5: layouts (TiDB default; authors' hardcoded split + our search's partition keys; same w/o partitions)
python $P/gen_tidb_default_layout.py $R/layouts/tidb_default.json
python $P/gen_authors_layout.py $R/results/best_advisor_0717_6000.txt $R/layouts/authors_derived_with_our_partitions.json | tee $R/results/step2/layout_comparison.txt
python $P/gen_authors_layout.py $R/results/best_advisor_0717_6000.txt $R/layouts/authors_derived_nopart.json --no-partitions > /dev/null

# Task 4: build databases from `ch` (ch stays the pristine source)
python $P/apply_layout.py $R/layouts/tidb_default.json --src ch --dst ch_tidb --manifest $R/layouts/ch_tidb.manifest.json | tee $R/logs/apply_ch_tidb.log
python $P/apply_layout.py $R/layouts/authors_derived_with_our_partitions.json --src ch --dst ch_test --manifest $R/layouts/ch_test.manifest.json | tee $R/logs/apply_ch_test.log
# optional: our own search output applied literally (needs a query rewriter to be benchmarked; built for inspection only)
python $P/apply_layout.py $R/results/best_advisor_0717_6000.txt --src ch --dst ch_own --manifest $R/layouts/ch_own.manifest.json | tee $R/logs/apply_ch_own.log || true
for d in ch_tidb ch_test; do
  $M $d -e "CREATE TABLE IF NOT EXISTS fresh_probe (id BIGINT PRIMARY KEY, ts DOUBLE); ALTER TABLE fresh_probe SET TIFLASH REPLICA 1;"
done
until [ "$($M -N -e "SELECT COUNT(*) FROM information_schema.tiflash_replica WHERE TABLE_NAME='fresh_probe' AND AVAILABLE=1")" = "2" ]; do sleep 3; done

# Case-fixed rewritten SQL (restores literal case lost by the upstream rewriter)
python $P/fix_rewrite_case.py $R/sql/workloadd_rewrite_0325_casefixed.sql

# Result-equivalence + single-client latency check of all 22 queries
python $P/query_check.py $R/results/step2/query_check.json ch_tidb:$W/workloadd.sql \
  ch_test:$R/sql/workloadd_rewrite_0325_casefixed.sql ch_test:$W/workloadd_rewrite_0325.sql | tail -22

# Task 6: Balanced benchmark (4 TP + 4 AP clients, 200 ops each, 1 warm-up + 3 reps per system)
N=${N:-200} TPC=${TPC:-4} APC=${APC:-4} REPS=${REPS:-3} bash "$R/scripts/run_bench_step2.sh"

# Sensitivity: same vertical split without horizontal partitions (system jasper_nopart)
[ "${RUN_NOPART:-1}" = "1" ] && N=${N:-200} TPC=${TPC:-4} APC=${APC:-4} REPS=${REPS:-3} bash "$R/scripts/run_bench_step2_np.sh"
cat $R/results/step2/balanced_${TPC:-4}tp_${APC:-4}ap_n${N:-200}/aggregate.txt

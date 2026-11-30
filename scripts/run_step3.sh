#!/usr/bin/env bash
# Step 3 end to end (tasks 1-6): 50-warehouse scale-up, E1 (sync on/off), estimator metadata + seeded
# search, Jasper DBs at 50 wh, E2/E3 benchmark, plots. Prereq: scripts/setup.sh (cluster up, `ch` 4 wh loaded,
# step 2 done: ch_tidb, layouts/, sql/workloadd_rewrite_0325_casefixed.sql).
# Re-runnable: finished stages and runs are skipped. Needs ~64+ GB RAM (r6i.4xlarge: 16 vCPU / 123 GB).
set -euo pipefail
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; P=$R/jasper_repro; source ~/venv/bin/activate
export PYTHONPATH=~/Jasper/dev
M="mysql -h 127.0.0.1 -P 4000 -u root"
mkdir -p $R/results/step3 $R/logs/step3 $R/layouts
# E6/E7: memory limits come from configs/tikv.toml + configs/tiflash.toml (scripts/start_cluster.sh); re-assert the 24 GiB block cache
$M -e "SET CONFIG tikv \`storage.block-cache.capacity\`='24GiB'"; $M -e "SET GLOBAL tidb_server_memory_limit='16GB'"

# Task 1: load ch50 (go-tpc) + date fix + TiFlash replicas + ANALYZE + stats
if [ "$($M -N -e "SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='ch50'")" = "0" ]; then
  WH=50 DB=ch50 T=8 bash "$R/scripts/load_ch50.sh"
fi
DB=ch50 bash "$R/scripts/post_load_ch50.sh"

# E1 prerequisite + task 4a: row-only copy (E1 sync-off target) and the hardcoded split w/o partitions
db_exists() { [ "$($M -N -e "SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='$1'")" = "1" ]; }
db_exists ch50_row     || APPLY_THREADS=6 python $P/apply_layout.py $R/layouts/tidb_default.json --src ch50 --dst ch50_row --no-tiflash --manifest $R/layouts/ch50_row.manifest.json | tee $R/logs/step3/apply_ch50_row.log
db_exists ch50_test_np || APPLY_THREADS=6 python $P/apply_layout.py $R/layouts/authors_derived_nopart.json --src ch50 --dst ch50_test_np --manifest $R/layouts/ch50_test_np.manifest.json | tee $R/logs/step3/apply_ch50_test_np.log
db_exists ch_row       || APPLY_THREADS=4 python $P/apply_layout.py $R/layouts/tidb_default.json --src ch --dst ch_row --no-tiflash --manifest $R/layouts/ch_row.manifest.json | tee $R/logs/step3/apply_ch_row.log

# Task 3: estimator metadata for ch50 (shadow package) + seeded searches (3 seeds x 2 variants + determinism repeat)
python $P/gen_estimator_meta.py --db ch --compare > $R/results/step3/estimator_meta_compare_4wh.txt
bash "$R/scripts/run_advisor_step3.sh"
python $P/compare_search.py $R/results/step3/search > $R/results/step3/search/comparison.txt

# Task 4b: hardcoded split + partitions of the seed-1 ch50 search
python $P/gen_authors_layout.py $R/results/step3/search/meta_seed1/Output/best_advisor_0717_6000.txt \
  $R/layouts/ch50_authors_split_seed1_partitions.json > $R/results/step3/layout_comparison_ch50_seed1.txt
if ! db_exists ch50_test; then
  t0=$(date +%s)
  APPLY_THREADS=6 python $P/apply_layout.py $R/layouts/ch50_authors_split_seed1_partitions.json --src ch50 --dst ch50_test \
    --manifest $R/layouts/ch50_test.manifest.json > $R/logs/step3/apply_ch50_test.log 2>&1
  echo "rc=$? BUILD_S $(( $(date +%s)-t0 ))" >> $R/logs/step3/apply_ch50_test.log
fi
for d in ch50 ch50_test_np ch50_test; do
  $M $d -e "CREATE TABLE IF NOT EXISTS fresh_probe (id BIGINT PRIMARY KEY, ts DOUBLE); ALTER TABLE fresh_probe SET TIFLASH REPLICA 1;"
done
until [ "$($M -N -e "SELECT COUNT(*) FROM information_schema.tiflash_replica WHERE AVAILABLE=0")" = "0" ]; do sleep 5; done
W=~/Jasper/dev/workload
[ -f $R/results/step3/query_check_ch50_np.json ] || python $P/query_check.py $R/results/step3/query_check_ch50_np.json \
  ch50:$W/workloadd.sql ch50_test_np:$R/sql/workloadd_rewrite_0325_casefixed.sql > $R/results/step3/query_check_ch50_np.txt

# Tasks 2, 5, 6: E1 (50 wh, 4 wh), ch50_test query check, E2/E3 in priority order, plots
# (step 3 used scripts/run_bench_queue_step3.sh with the threaded driver; step 3b replaces it)
bash "$R/scripts/run_bench_queue_step3b.sh"
python $P/plot_step3b.py

#!/usr/bin/env bash
# Step 3 task 3: estimator metadata for ch50 + seeded MCTS search (upstream advisor.py unmodified, 6000 it.)
#   variant "meta"     : shadow estimator with ch_partition_meta / ch_columns_ranges_meta regenerated from ch50
#   variant "metacard" : + hardcoded row-count literals in ch_query_params / ch_query_card scaled to ch50
# seeds 1,2,3 per variant (+ a repeat of seed 1 of "meta" as a determinism check)
set -u
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; P=$R/jasper_repro; source ~/venv/bin/activate
OUT=$R/results/step3/search; mkdir -p $OUT
python $P/gen_estimator_meta.py --db ch50 --out $R/shadow/ch50_meta > $OUT/gen_meta.log 2>&1
python $P/gen_estimator_meta.py --db ch50 --out $R/shadow/ch50_metacard --scale-card --ref-db ch > $OUT/gen_metacard.log 2>&1
one() { # variant seed tag
  local wd=$OUT/$3; [ -f $wd/run.json ] && { echo "skip $3"; return; }
  mkdir -p $wd
  PYTHONHASHSEED=$2 python -u $P/run_advisor_seeded.py --seed $2 --shadow $R/shadow/ch50_$1 --workdir $wd > $wd/advisor.log 2>&1
  echo "$(date +%T) $3 $(tail -1 $wd/advisor.log)"; }
for s in 1 2 3; do one meta $s meta_seed$s; done
one meta 1 meta_seed1_repeat
for s in 1 2 3; do one metacard $s metacard_seed$s; done
echo SEARCH_DONE

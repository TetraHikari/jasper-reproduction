#!/usr/bin/env bash
# Step 3 tasks 2+5: all measurements, priority order, resumable (bench_step3.py skips finished runs).
set -u
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; P=$R/jasper_repro; source ~/venv/bin/activate; W=~/Jasper/dev/workload
NAP=${NAP:-10}        # AP queries per AP client at 50 wh (TP ops per TP client = ratio * NAP)
NAP4=${NAP4:-40}      # same at 4 wh (queries ~10x faster)
until grep -q BUILD_S $R/logs/step3/apply_ch50_test.log; do sleep 10; done
# E1 at 50 wh (TiDB default layout = ch50; sync off = TP clients on row-only ch50_row)
python $P/bench_step3.py e1 --db ch50 --row-db ch50_row --wh 50 --ratios 1,10 --threads 8 --ap-ops $NAP --out $R/results/step3/e1_50wh
# result equivalence of ch50_test (split + partitions) vs ch50
[ -f $R/results/step3/query_check_ch50_test.json ] || python $P/query_check.py $R/results/step3/query_check_ch50_test.json \
   ch50:$W/workloadd.sql ch50_test:$R/sql/workloadd_rewrite_0325_casefixed.sql > $R/results/step3/query_check_ch50_test.txt 2>&1
# E2/E3 priority: 10:1@8 > 1:1@8
SYS=tidb:ch50,jasper_np:ch50_test_np,jasper:ch50_test
python $P/bench_step3.py e2 --wh 50 --ratios 10 --threads 8 --ap-ops $NAP --systems $SYS --out $R/results/step3/e2_50wh
python $P/bench_step3.py e2 --wh 50 --ratios 1 --threads 8 --ap-ops $NAP --systems $SYS --out $R/results/step3/e2_50wh
# E1 at 4 wh (scale comparison): sync on = ch_tidb, sync off = TP on ch_row
python $P/bench_step3.py e1 --db ch_tidb --row-db ch_row --wh 4 --ratios 1,10 --threads 8 --ap-ops $NAP4 --out $R/results/step3/e1_4wh
# E2/E3 at 4 threads: 10:1@4 > 1:1@4
python $P/bench_step3.py e2 --wh 50 --ratios 10 --threads 4 --ap-ops $NAP --systems $SYS --out $R/results/step3/e2_50wh
python $P/bench_step3.py e2 --wh 50 --ratios 1 --threads 4 --ap-ops $NAP --systems $SYS --out $R/results/step3/e2_50wh
python $P/plot_step3.py
echo QUEUE_DONE

#!/usr/bin/env bash
# Step 3b: all measurements with the multi-process driver (htap_driver_mp.py, CHANGES X4), priority order.
# Resumable (bench_step3.py skips runs whose summary.json exists).
set -u
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; P=$R/jasper_repro; source ~/venv/bin/activate
NAP=${NAP:-20}     # AP queries per AP client at 50 wh (TP txns per TP client = ratio * NAP)
NAP4=${NAP4:-40}   # 4 wh E1 (same as the threaded step-3 E1)
B="python $P/bench_step3.py"
# 1. driver validation at 4 wh: E1 (OLAP-only vs OLTP running vs sync off), then the step-2 balanced comparison
$B e1 --db ch_tidb --row-db ch_row --wh 4 --ratios 1,10 --threads 8 --ap-ops $NAP4 --olap-only --out $R/results/step3/e1_4wh_mp
$B e2 --wh 4 --ratios 1 --threads 8 --ap-ops 200 --systems tidb:ch_tidb,jasper_np:ch_test_np,jasper:ch_test --out $R/results/step3/step2_balanced_mp
# 2+3. 50 wh at 8 threads: E1 (tidb = sync on, sync_off = TP on ch50_row) interleaved with E2/E3, + OLAP-only reference
S4=tidb:ch50,sync_off:ch50:ch50_row,jasper_np:ch50_test_np,jasper:ch50_test
S3=tidb:ch50,jasper_np:ch50_test_np,jasper:ch50_test
$B e2 --wh 50 --ratios 10 --threads 8 --ap-ops $NAP --systems $S4 --olap-only --out $R/results/step3/e2_50wh
$B e2 --wh 50 --ratios 1 --threads 8 --ap-ops $NAP --systems $S4 --out $R/results/step3/e2_50wh
$B e2 --wh 50 --ratios 10 --threads 16 --ap-ops $NAP --systems $S3 --out $R/results/step3/e2_50wh
$B e2 --wh 50 --ratios 1 --threads 16 --ap-ops $NAP --systems $S3 --out $R/results/step3/e2_50wh
$B e2 --wh 50 --ratios 10 --threads 4 --ap-ops $NAP --systems $S3 --out $R/results/step3/e2_50wh
$B e2 --wh 50 --ratios 1 --threads 4 --ap-ops $NAP --systems $S3 --out $R/results/step3/e2_50wh
$B e2 --wh 50 --ratios 1to10 --threads 8 --ap-ops 2 --systems $S3 --out $R/results/step3/e2_50wh
echo QUEUE_DONE

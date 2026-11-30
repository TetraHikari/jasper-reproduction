#!/usr/bin/env bash
# Step 3 task 4a + E1 prerequisite: after date_fix of ch50, build (in parallel)
#   ch50_row     = TiDB default layout, row store only (no TiFlash) -> E1 sync-off OLTP target
#   ch50_test_np = hardcoded Jasper vertical split, no horizontal partitions
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; P=$R/jasper_repro; source ~/venv/bin/activate
until grep -q DATE_FIX_S $R/logs/step3/post_load_ch50.log 2>/dev/null; do sleep 10; done
( t0=$(date +%s); python $P/apply_layout.py $R/layouts/tidb_default.json --src ch50 --dst ch50_row --no-tiflash \
    --manifest $R/layouts/ch50_row.manifest.json > $R/logs/step3/apply_ch50_row.log 2>&1; echo "rc=$? BUILD_S $(( $(date +%s)-t0 ))" >> $R/logs/step3/apply_ch50_row.log ) &
( t0=$(date +%s); python $P/apply_layout.py $R/layouts/authors_derived_nopart.json --src ch50 --dst ch50_test_np \
    --manifest $R/layouts/ch50_test_np.manifest.json > $R/logs/step3/apply_ch50_test_np.log 2>&1; echo "rc=$? BUILD_S $(( $(date +%s)-t0 ))" >> $R/logs/step3/apply_ch50_test_np.log ) &
wait

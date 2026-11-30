#!/usr/bin/env bash
# Step 3 task 1 (after scripts/load_ch50.sh): date fix, TiFlash replica on every table, ANALYZE, stats. Re-runnable.
set -euo pipefail
DB=${DB:-ch50}; R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; M="mysql -h 127.0.0.1 -P 4000 -u root"
L=$R/logs/step3/post_load_$DB.log; touch $L
source ~/venv/bin/activate
T="warehouse district customer history new_order orders order_line item stock nation region supplier"
t0=$(date +%s)
if [ "$($M -N -e "SELECT MAX(o_entry_d) > '2025-01-01' FROM $DB.orders")" = "1" ]; then
  python $R/jasper_repro/date_fix.py $DB >> $L 2>&1
  t1=$(date +%s); echo "DATE_FIX_S $((t1-t0))" >> $L
fi
t1=$(date +%s)
for t in $T; do $M -D $DB -e "ALTER TABLE $t SET TIFLASH REPLICA 1"; done
until [ "$($M -N -e "SELECT COUNT(*) FROM information_schema.tiflash_replica WHERE TABLE_SCHEMA='$DB' AND AVAILABLE=1")" = "12" ]; do sleep 10; done
t2=$(date +%s); echo "TIFLASH_SYNC_WAIT_S $((t2-t1))" >> $L
$M -D $DB -e "ANALYZE TABLE ${T// /, }" > /dev/null
t3=$(date +%s); echo "ANALYZE_S $((t3-t2))" >> $L
$M -D $DB -e "CREATE TABLE IF NOT EXISTS fresh_probe (id BIGINT PRIMARY KEY, ts DOUBLE); ALTER TABLE fresh_probe SET TIFLASH REPLICA 1;"
until [ "$($M -N -e "SELECT COUNT(*) FROM information_schema.tiflash_replica WHERE TABLE_SCHEMA='$DB' AND TABLE_NAME='fresh_probe' AND AVAILABLE=1")" = "1" ]; do sleep 3; done
OUT=$R/results/step3/load_stats_$DB.txt
{ echo "# $DB load stats ($(date -Is))"; grep -h -E "_S " $R/logs/step3/load_$DB.log $L || true
  echo "## row counts"; for t in $T; do echo "$t $($M -N -D $DB -e "SELECT COUNT(*) FROM $t")"; done
  echo "## TiKV (information_schema.TABLES data+index length, estimate) MB"
  $M -N -e "SELECT ROUND(SUM(DATA_LENGTH+INDEX_LENGTH)/1048576) FROM information_schema.TABLES WHERE TABLE_SCHEMA='$DB'"
  echo "## TiFlash (information_schema.TIFLASH_TABLES TOTAL_SIZE) MB"
  $M -N -e "SELECT ROUND(SUM(TOTAL_SIZE)/1048576) FROM information_schema.TIFLASH_TABLES WHERE TIDB_DATABASE='$DB'"
  echo "## du of cluster data dirs (all DBs)"; du -sh ~/.tiup/data/jasper/tikv-0 ~/.tiup/data/jasper/tiflash-0; df -h / | tail -1; } > $OUT
echo POST_LOAD_DONE >> $L
cat $OUT

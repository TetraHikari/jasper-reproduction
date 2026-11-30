#!/usr/bin/env bash
# Step 3 task 1: load CH-benCHmark at WH warehouses into DB $DB with go-tpc (tpcc prepare, then ch prepare).
set -euo pipefail
WH=${WH:-50}; DB=${DB:-ch50}; T=${T:-8}
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; M="mysql -h 127.0.0.1 -P 4000 -u root"
L=$R/logs/step3/load_$DB.log; : > $L
t0=$(date +%s)
$M -e "CREATE DATABASE IF NOT EXISTS $DB"
~/.tiup/bin/tiup bench tpcc prepare -H 127.0.0.1 -P 4000 -D $DB --warehouses $WH -T $T >> $L 2>&1
t1=$(date +%s); echo "TPCC_PREPARE_S $((t1-t0))" >> $L
~/.tiup/bin/tiup bench ch prepare -H 127.0.0.1 -P 4000 -D $DB --warehouses $WH -T $T >> $L 2>&1
t2=$(date +%s); echo "CH_PREPARE_S $((t2-t1))" >> $L
echo LOAD_DONE >> $L

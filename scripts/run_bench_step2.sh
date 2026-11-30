#!/bin/bash
# Task 6: TiDB default vs Jasper, Balanced (1:1) mix, 4 TP + 4 AP clients, N ops per client.
# 1 warm-up (discarded) + 3 measured reps per system, interleaved. Also a sensitivity system
# "jasper_upstreamsql" = Jasper layout with the upstream (lower-cased literals) rewritten SQL.
set -u
source ~/venv/bin/activate
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
N=${N:-200}; TPC=${TPC:-4}; APC=${APC:-4}; REPS=${REPS:-3}
OUT=$R/results/step2/balanced_${TPC}tp_${APC}ap_n${N}
W=~/Jasper/dev/workload
mkdir -p $OUT; cd $W
D=$R/jasper_repro/htap_driver.py
run() { # system db module sql tag seed
  echo "$(date +%T) start $5"; python $D --system $1 --db $2 --oltp-module $3 --olap-sql $4 \
    --tp-clients $TPC --ap-clients $APC --tp-ops $N --ap-ops $N --seed $6 --tag $5 --out $OUT > $OUT/$5.console.log 2>&1
  echo "$(date +%T) done $5 rc=$?"; sleep 10; }
TIDB="tidb ch_tidb test_tidb $W/workloadd.sql"
JASP="jasper ch_test test_advisor $R/sql/workloadd_rewrite_0325_casefixed.sql"
JUP="jasper_upstreamsql ch_test test_advisor $W/workloadd_rewrite_0325.sql"
run $TIDB warmup_tidb 0
run $JASP warmup_jasper 0
for r in $(seq 1 $REPS); do
  run $TIDB tidb_rep$r $r
  run $JASP jasper_rep$r $r
  run $JUP jasper_upstreamsql_rep$r $r
done
python $R/jasper_repro/aggregate.py $OUT > $OUT/aggregate.txt
echo "$(date +%T) ALL DONE"

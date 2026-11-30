#!/bin/bash
# Sensitivity: Jasper's hardcoded vertical split WITHOUT our search's horizontal partitions (ch_test_np),
# same driver/config as scripts/run_bench_step2.sh; results land in the same directory (system "jasper_nopart").
set -u
source ~/venv/bin/activate; export PYTHONPATH=~/Jasper/dev
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; W=~/Jasper/dev/workload; M="mysql -h 127.0.0.1 -P 4000 -u root"
N=${N:-200}; TPC=${TPC:-4}; APC=${APC:-4}; REPS=${REPS:-3}
OUT=$R/results/step2/balanced_${TPC}tp_${APC}ap_n${N}
python $R/jasper_repro/apply_layout.py $R/layouts/authors_derived_nopart.json --src ch --dst ch_test_np --manifest $R/layouts/ch_test_np.manifest.json > $R/logs/apply_ch_test_np.log 2>&1
$M ch_test_np -e "CREATE TABLE IF NOT EXISTS fresh_probe (id BIGINT PRIMARY KEY, ts DOUBLE); ALTER TABLE fresh_probe SET TIFLASH REPLICA 1;"
until [ "$($M -N -e "SELECT COUNT(*) FROM information_schema.tiflash_replica WHERE TABLE_SCHEMA='ch_test_np' AND AVAILABLE=0")" = "0" ]; do sleep 3; done
sleep 5
cd $W
for tag in warmup_jasper_nopart $(seq -f "jasper_nopart_rep%g" 1 $REPS); do
  seed=${tag##*rep}; [ "$tag" = warmup_jasper_nopart ] && seed=0
  echo "$(date +%T) start $tag"
  python $R/jasper_repro/htap_driver.py --system jasper_nopart --db ch_test_np --oltp-module test_advisor \
    --olap-sql $R/sql/workloadd_rewrite_0325_casefixed.sql --tp-clients $TPC --ap-clients $APC --tp-ops $N --ap-ops $N \
    --seed $seed --tag $tag --out $OUT > $OUT/$tag.console.log 2>&1
  echo "$(date +%T) done $tag rc=$?"; sleep 10
done
python $R/jasper_repro/aggregate.py $OUT > $OUT/aggregate.txt
echo "$(date +%T) ALL DONE"

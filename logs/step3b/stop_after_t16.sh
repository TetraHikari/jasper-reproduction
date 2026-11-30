#!/usr/bin/env bash
# budget stop: end the queue once 10:1@16 is aggregated (1:1@16, @4 and 1:10 not run)
until [ -f ~/Jasper-repro/results/step3/e2_50wh/tpap10to1_t16/aggregate.txt ]; do sleep 3; done
pkill -f run_bench_queue_step3b.sh; pkill -f bench_step3.py; sleep 1; pkill -f htap_driver_mp.py
sleep 3; mkdir -p ~/Jasper-repro/results/step3/_aborted_budget; mv ~/Jasper-repro/results/step3/e2_50wh/tpap1to1_t16 ~/Jasper-repro/results/step3/_aborted_budget/ 2>/dev/null
echo "$(date +%T) queue stopped (budget) after 10:1@16" >> ~/Jasper-repro/logs/step3b/queue.log

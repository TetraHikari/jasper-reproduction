#!/bin/bash
# Extra repetitions of the full MCTS search (unseeded upstream code) to check stability.
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source ~/venv/bin/activate; cd ~/Jasper/dev; export PYTHONPATH=~/Jasper/dev
for i in 2 3; do
  S=$(date +%s.%N); python -u advisor.py > $R/results/advisor_full_run$i.log 2>&1; E=$(date +%s.%N)
  echo "run$i wall_s=$(echo "$E - $S" | bc)" >> $R/results/advisor_full.time
  cp Output/best_advisor_0717_6000.txt $R/results/best_advisor_0717_6000_run$i.txt
done
# restore run1 as the canonical Output file
cp $R/results/best_advisor_0717_6000.txt Output/best_advisor_0717_6000.txt

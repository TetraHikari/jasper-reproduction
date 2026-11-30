#!/bin/bash
# E4: full MCTS search, upstream advisor.py unmodified (6000 iterations, max_depth 25)
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source ~/venv/bin/activate
cd ~/Jasper/dev
export PYTHONPATH=~/Jasper/dev
START=$(date +%s.%N)
python -u advisor.py > $R/results/advisor_full.log 2>&1
RC=$?
END=$(date +%s.%N)
echo "rc=$RC wall_s=$(echo "$END - $START" | bc)" > $R/results/advisor_full.time
cp Output/best_advisor_0717_6000.txt $R/results/best_advisor_0717_6000.txt

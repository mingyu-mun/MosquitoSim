#!/usr/bin/env bash
# ALFWorld loop rerun (12/01 19:00) with forced <action> after an unfinished thought. Old run kept in runs/ALF_v0.
cd ~/arena
until [ "$(grep -cE 'done |FAILED' alfsmoke.log)" -ge 3 ]; do sleep 30; done
python3 repo/scripts/arena/arena_run.py --jobs jobs_alf.json --out ~/arena/runs/ALF --slots 0,1,2 > alf.log 2>&1
echo done > chain15.done

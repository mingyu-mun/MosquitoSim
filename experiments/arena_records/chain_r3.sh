#!/usr/bin/env bash
# After round 2: collect own experience on the familiar split, build the memory, run memory candidates and the
# flagged image candidates. Runs unattended.
cd ~/arena
until grep -q "all done" r2.log; do sleep 60; done
C="python3 repo/scripts/arena/candidates.py"; RUN="python3 repo/scripts/arena/arena_run.py"
$C --names T02,T03,T23,T19 --seeds 1,2 --split familiar > jobs_r3a.json
$RUN --jobs jobs_r3a.json --out ~/arena/runs/R3a --slots 0,1,2,0,1,2 > r3a.log 2>&1
python3 repo/scripts/arena/build_memory.py runs/R3a --out ~/arena/mem_ko.txt --lang ko --top 4 > mem_build.log 2>&1
python3 repo/scripts/arena/build_memory.py runs/R3a --out ~/arena/mem_en.txt --lang en --top 4 >> mem_build.log 2>&1
$C --names M1,M2,M3,M4,M5 --seeds 1,2,3 > jobs_r3b.json
$RUN --jobs jobs_r3b.json --out ~/arena/runs/R3 --slots 0,1,2,0,1,2 > r3b.log 2>&1
$C --names A1,A5,A6,A8,I14,I15,I11,I18,I22 --seeds 1 > jobs_r3c.json
$RUN --jobs jobs_r3c.json --out ~/arena/runs/R3img --slots 0,1,2,0,1,2 > r3c.log 2>&1
echo "chain done" > chain_r3.done

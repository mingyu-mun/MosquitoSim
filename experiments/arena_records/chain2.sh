#!/usr/bin/env bash
# After round 2 (11/30-12/01 night): (1) the fixed build (render fix + run in background) - reproduction and image
# candidates, seed 1; (2) own-experience collection on the familiar split and memory candidates (old build, text only).
cd ~/arena
until grep -q "all done" r2.log; do sleep 60; done
C="python3 repo/scripts/arena/candidates.py"; RUN="python3 repo/scripts/arena/arena_run.py"
NB=/home/stadymoon/arena/build_new/Linux/MosquitoSim.x86_64
$C --names R_fixed,R_nearest,R_rule_masked,R_rule_oracle,T00,T01,T21,I01,I02,I03,I04,I05,I07,I08,I09,I13,I17,I21,I25,I26,A5,A8,E24,E25,E26,E27,E28 --seeds 1 --build $NB > jobs_n1.json
$RUN --jobs jobs_n1.json --out ~/arena/runs/N1 --slots 0,1,2,0,1,2 > n1.log 2>&1
$C --names T02,T03,T23,T19 --seeds 1,2 --split familiar > jobs_r3a.json
$RUN --jobs jobs_r3a.json --out ~/arena/runs/R3a --slots 0,1,2,0,1,2 > r3a.log 2>&1
python3 repo/scripts/arena/build_memory.py runs/R3a --out ~/arena/mem_ko.txt --lang ko --top 4 > mem_build.log 2>&1
python3 repo/scripts/arena/build_memory.py runs/R3a --out ~/arena/mem_en.txt --lang en --top 4 >> mem_build.log 2>&1
$C --names M1,M2,M3,M4,M5 --seeds 1,2,3 > jobs_r3b.json
$RUN --jobs jobs_r3b.json --out ~/arena/runs/R3 --slots 0,1,2,0,1,2 > r3b.log 2>&1
echo "chain done" > chain_r3.done

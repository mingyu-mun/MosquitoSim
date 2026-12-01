#!/usr/bin/env bash
# Round 4 (12/01), runs by itself after chain4: more own experience on familiar, three memories, 8 candidates x 3 seeds.
cd ~/arena
until [ -f chain4.done ]; do sleep 60; done
C="python3 repo/scripts/arena/candidates.py"; RUN="python3 repo/scripts/arena/arena_run.py"; BM="python3 repo/scripts/arena/build_memory.py"
$C --names T20,T21,M3 --seeds 1,2 --split familiar > jobs_r4a.json
$RUN --jobs jobs_r4a.json --out ~/arena/runs/R4a --slots 0,1,2,0,1,2 > r4a.log 2>&1
$BM runs/R3a --out ~/arena/mem_ko6.txt --lang ko --top 6 > mem4_build.log 2>&1
$BM runs/R3a runs/R4a/T20_en_ev runs/R4a/T21_cot --out ~/arena/mem2_ko.txt --lang ko --top 4 >> mem4_build.log 2>&1
$BM runs/R4a/M3_mem_cot --out ~/arena/mem3_ko.txt --lang ko --top 4 >> mem4_build.log 2>&1
$C --names M6,M7,M8,M9,M10,M13,M14,M16 --seeds 1,2,3 > jobs_r4.json
$RUN --jobs jobs_r4.json --out ~/arena/runs/R4 --slots 0,1,2,0,1,2 > r4.log 2>&1
echo done > chain5.done

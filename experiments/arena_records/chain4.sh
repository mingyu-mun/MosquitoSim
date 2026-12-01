#!/usr/bin/env bash
# Morning 12/01: finals (val seeds 4-5 + new_room seeds 1-3), vision probe before/after the render fix, OOM reruns.
cd ~/arena
C="python3 repo/scripts/arena/candidates.py"; RUN="python3 repo/scripts/arena/arena_run.py"
NB=/home/stadymoon/arena/build_new/Linux/MosquitoSim.x86_64
./probe_imgs.sh > probe_imgs.log 2>&1 &
F=M3,T21,T20,R_fixed,R_nearest,R_rule_masked,R_rule_oracle,T00,T01
$C --names $F --seeds 4,5 > jf1.json
$C --names $F --seeds 1,2,3 --split new_room > jf2.json
python3 -c "
import json
j=json.load(open('jf1.json'))+json.load(open('jf2.json'))
slow=lambda x: x['cfg'].get('decode',{}).get('mode','greedy')!='greedy'
j.sort(key=lambda x:(not slow(x)))
json.dump(j,open('jobs_final.json','w'),ensure_ascii=False,indent=1)"
$RUN --jobs jobs_final.json --out ~/arena/runs/F1 --slots 0,1,2,0,1,2 > f1.log 2>&1
wait
PY=~/MosquitoSim/.venv-planner/bin/python; M=~/MosquitoSim/models/Qwen3-VL-4B-Instruct
for t in old new; do
  g=$([ $t = old ] && echo 0 || echo 1)
  CUDA_VISIBLE_DEVICES=$g PYTHONUTF8=1 $PY ed/python/planner_server/probe_vision.py --run probe_states/$t/eval/vlm__val__p1s1__fixed0 \
     --model $M --out probe_vision/$t > probe_vision_$t.log 2>&1 &
done
$C --names E27,A8,M3 --seeds 1 --build $NB > jobs_n2.json
$RUN --jobs jobs_n2.json --out ~/arena/runs/N2 --slots 2 --port-base 9500 > n2.log 2>&1
wait
echo done > chain4.done

#!/usr/bin/env bash
# Transfer study (12/01): agent / embodied checkpoints given this world's rules, answer format and situation captions.
# Pairs: ALFWorld-RL Qwen3-4B vs its base; Cosmos-Reason1-7B vs Qwen2.5-VL-7B; AgentLM-7B (reference).
cd ~/arena
PY=~/MosquitoSim/.venv-planner/bin/python; MD=~/arena/models
dl() { $PY -c "from huggingface_hub import snapshot_download as s; s('$1', local_dir='$MD/$2')" >> agent_dl.log 2>&1 && echo "ok $2" >> agent_dl.log || echo "FAILED $2" >> agent_dl.log; }
dl Marquis03/G-Skill_Qwen3-4B-Instruct-2507_ALFWorld_GRPO gskill-qwen3-4b &
dl Qwen/Qwen3-4B-Instruct-2507 qwen3-4b-2507 &
dl nvidia/Cosmos-Reason1-7B cosmos-reason1-7b &
dl Qwen/Qwen2.5-VL-7B-Instruct qwen2.5-vl-7b &
dl zai-org/agentlm-7b agentlm-7b &
wait
until [ -f chain7.done ]; do sleep 60; done
git -C repo fetch -q hub && git -C repo merge -q --ff-only hub/arena/vlm
C="python3 repo/scripts/arena/candidates.py"; NB=/home/stadymoon/arena/build_new/Linux/MosquitoSim.x86_64
: > jobs_agent.part
for m in gskill-qwen3-4b qwen3-4b-2507 agentlm-7b; do
  [ -f $MD/$m/config.json ] && $C --names T01,M3 --seeds 1,2,3 --build $NB --model $MD/$m --suffix $m >> jobs_agent.part && echo >> jobs_agent.part
done
for m in cosmos-reason1-7b qwen2.5-vl-7b; do
  [ -f $MD/$m/config.json ] && $C --names T00,T01,M3,I27 --seeds 1,2,3 --build $NB --model $MD/$m --suffix $m >> jobs_agent.part && echo >> jobs_agent.part
done
python3 - <<'PY'
import json
txt=open("jobs_agent.part").read()
dec=json.JSONDecoder(); i=0; jobs=[]
while i < len(txt):
    while i < len(txt) and txt[i].isspace(): i += 1
    if i >= len(txt): break
    obj, i = dec.raw_decode(txt, i); jobs += obj
slow=lambda j: j["cfg"].get("decode",{}).get("mode","greedy")!="greedy"
jobs.sort(key=lambda j:(not slow(j)))
json.dump(jobs, open("jobs_agent.json","w"), ensure_ascii=False, indent=1); print(len(jobs), "jobs")
PY
python3 repo/scripts/arena/arena_run.py --jobs jobs_agent.json --out ~/arena/runs/AG --slots 0,1,2 > ag.log 2>&1
echo done > chain8.done

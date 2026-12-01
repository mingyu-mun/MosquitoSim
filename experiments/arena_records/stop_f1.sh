#!/usr/bin/env bash
# Stop the finals chain (chain4) and the queued round 4 (chain5), with every process they started.
for name in chain4.sh chain5.sh; do
  for pid in $(ps -u stadymoon -o pid=,args= | awk -v n="./$name" '$2=="bash" && $3==n {print $1}'); do
    sid=$(ps -o sid= -p $pid | tr -d " ")
    echo "stop $name pid $pid session $sid"
    kill -- -$sid 2>/dev/null
  done
done
sleep 3
# planner servers run in their own sessions: those of the finals
for pid in $(ps -u stadymoon -o pid=,args= | awk '/server.py/ && /runs\/F1\// {print $1}'); do echo "stop server $pid"; kill $pid; done
sleep 2
ps -u stadymoon -o pid=,args= | awk '/MosquitoSim.x86_64|server.py|evaluate.py|arena_run|chain/' | cut -c1-120
nvidia-smi --query-gpu=index,memory.used --format=csv,noheader

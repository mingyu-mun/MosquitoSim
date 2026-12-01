#!/usr/bin/env bash
for pid in $(ps -u stadymoon -o pid=,args= | awk '$2=="bash" && $3=="./chain10.sh" {print $1}'); do
  sid=$(ps -o sid= -p $pid | tr -d " "); echo "stop chain10 session $sid"; kill -- -$sid 2>/dev/null; done
sleep 3
for pid in $(ps -u stadymoon -o pid=,args= | awk '/server.py/ && /runs\/WD\// {print $1}'); do echo "stop server $pid"; kill $pid; done
sleep 2
ps -u stadymoon -o pid=,args= | awk '/MosquitoSim.x86_64|server.py|evaluate.py|arena_run|chain/' | cut -c1-100
nvidia-smi --query-gpu=index,memory.used --format=csv,noheader

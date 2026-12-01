#!/usr/bin/env bash
# Restart the lenient reruns with the fixed reading (decorated targets); chain10 keeps waiting for chain9.done.
cd ~/arena
for pid in $(ps -u stadymoon -o pid=,args= | awk '$2=="bash" && $3=="./chain9.sh" {print $1}'); do
  sid=$(ps -o sid= -p $pid | tr -d " "); echo "stop chain9 session $sid"; kill -- -$sid 2>/dev/null; done
sleep 3
for pid in $(ps -u stadymoon -o pid=,args= | awk '/server.py/ && /runs\/LN\// {print $1}'); do kill $pid; done
sleep 2
rm -rf runs/LN chain9.done
git -C repo fetch -q hub && git -C repo merge -q --ff-only hub/arena/vlm && git -C repo log --oneline -1
nohup setsid python3 repo/scripts/arena/arena_run.py --jobs jobs_lenient.json --out ~/arena/runs/LN --slots 0,1,2 > ln.log 2>&1 < /dev/null && echo done > chain9.done &

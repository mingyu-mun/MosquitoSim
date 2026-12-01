#!/usr/bin/env bash
cd ~/arena
for p in $(ps -u stadymoon -o pid=,args= | awk '/chain1[0-9]\.sh|arena_run\.py/ {print $1}'); do kill "$p" 2>/dev/null; done
sleep 3
for p in $(ps -u stadymoon -o pid=,args= | awk '/\/arena\/runs\// {print $1}'); do kill "$p" 2>/dev/null; done
sleep 15
for p in $(ps -u stadymoon -o pid=,args= | awk '/\/arena\/runs\// {print $1}'); do kill -9 "$p" 2>/dev/null; done
echo "$(date +%H:%M) stopped by user request" >> alf.log
ps -u stadymoon -o pid,etime,args | grep -E "[s]erver.py|[a]rena_run|[c]hain1|[x]86_64|[e]valuate"
nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader
grep -E "done |FAILED|chain17" alf.log | tail -12

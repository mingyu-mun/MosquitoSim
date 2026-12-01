#!/usr/bin/env bash
# 12/01 20:35: same 36 ALF jobs as chain15, reordered so every model's ALF runs before any ALFM (cross-model results first).
# Finished jobs are skipped by result.json.
cd ~/arena
python3 - <<'PY'
import json
j = json.load(open("jobs_alf.json"))
j = [x for x in j if x["name"].startswith("ALF_")] + [x for x in j if x["name"].startswith("ALFM_")]
json.dump(j, open("jobs_alf2.json", "w"), indent=1); print(len(j))
PY
python3 repo/scripts/arena/arena_run.py --jobs jobs_alf2.json --out ~/arena/runs/ALF --slots 0,1,2 >> alf.log 2>&1
echo done > chain15.done

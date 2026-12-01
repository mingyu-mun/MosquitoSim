import json, glob, csv, collections, sys
rows = []
for f in glob.glob("runs/*/*/*/decisions.jsonl"):
    parts = f.split("/"); rnd, name, run = parts[1], parts[2], parts[3]
    if not run.startswith("val_"): continue
    epf = f.replace("decisions.jsonl", "episodes.csv")
    try: eps = {r["episode"]: r for r in csv.DictReader(open(epf))}
    except FileNotFoundError: continue
    by = collections.defaultdict(list)
    for l in open(f):
        x = json.loads(l); by[x["episode"]].append(x)
    key = (rnd + "/" + name)
    s = collections.Counter()
    for ep, lst in by.items():
        lst.sort(key=lambda x: x["decision"])
        used = arrived_clear = detour_win = 0
        for i, x in enumerate(lst):
            c = x.get("command") or {}
            if c.get("subgoal") != "MOVE_TO": continue
            cand = {k["id"]: k for k in x.get("candidates") or []}.get(c.get("target"))
            s["mv"] += 1; s["mv_clear"] += bool(cand and cand.get("clear_path"))
            nxt = lst[i + 1]["events"] if i + 1 < len(lst) else []
            if "subgoal_achieved" in (nxt or []):
                s["mv_arrived"] += 1; arrived_clear = 1
                # after arriving, the next command is an APPROACH
                if i + 1 < len(lst) and (lst[i + 1].get("command") or {}).get("subgoal") == "APPROACH":
                    s["mv_then_appr"] += 1
            used = 1
        s["eps"] += 1; s["eps_mv"] += used
        if used and arrived_clear and eps.get(ep, {}).get("success") == "True": s["eps_detour_win"] += 1
        s["dec"] += len(lst)
    rows.append((key, s))
agg = collections.defaultdict(collections.Counter)
for k, s in rows: agg[k] += s
print(f"{'run':55s} {'MOVE_TO':>7s} {'%dec':>5s} {'clear':>6s} {'arrived':>7s} {'->APPR':>6s} {'eps w/ detour':>13s} {'detour+win':>10s}")
for k, s in sorted(agg.items(), key=lambda kv: -kv[1]["eps_detour_win"]):
    if s["mv"] < 5: continue
    print(f"{k:55s} {s['mv']:7d} {100*s['mv']//max(1,s['dec']):4d}% {100*s['mv_clear']//max(1,s['mv']):5d}% {100*s['mv_arrived']//max(1,s['mv']):6d}% {s['mv_then_appr']:6d} {s['eps_mv']:6d}/{s['eps']:<6d} {s['eps_detour_win']:10d}")

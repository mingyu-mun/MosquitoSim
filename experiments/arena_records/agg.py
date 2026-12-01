import json, glob, collections, os
os.chdir(os.path.expanduser("~/arena/runs"))
agg = collections.defaultdict(lambda: [0, 0, 0, 0])
for f in glob.glob("*/*/*/result.json"):
    try: r = json.load(open(f))
    except Exception: continue
    run, name, sd = f.split("/")[:3]
    k = (run, name, r.get("split", sd.split("_")[0]))
    a = agg[k]; a[0] += r.get("success", 0); a[1] += r.get("episodes", r.get("n", 0)); a[2] += 1
    a[3] += r.get("invalid", 0) if isinstance(r.get("invalid"), int) else 0
for k in sorted(agg):
    s, n, j, inv = agg[k]
    print(*k, f"{s}/{n}", f"jobs={j}", sep="\t")

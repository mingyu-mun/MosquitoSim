import json, sys, glob
for f in sorted(glob.glob(sys.argv[1] + "/*/*/decisions.jsonl")):
    rs = [json.loads(l) for l in open(f)]
    fo = [r for r in rs if (r.get("detail") or {}).get("alf_forced")]
    print(f, len(rs), "invalid", sum(1 for r in rs if r.get("valid") is False), "forced", len(fo),
          "err", sum(1 for r in rs if r.get("error")))
    for r in fo[:2]:
        print("   ", repr(r["detail"]["raw"][0][-120:]), "->", r.get("command"))

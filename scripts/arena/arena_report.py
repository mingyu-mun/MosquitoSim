#!/usr/bin/env python3
"""Arena table (11/30): success per candidate, paired tests and a Bradley-Terry rating.

    python3 scripts/arena/arena_report.py ~/arena/runs/R1 [~/arena/runs/R2 ...] [--base T00_a0] [--split val]

Episodes are paired: the same split, eval seed and episode id is the same room and start for every planner.
- success / caught / timeout per candidate (summed over the seeds it has),
- paired comparison with --base on the episodes both have: wins/losses and an exact McNemar p (two-sided),
- Bradley-Terry strength from every pair of candidates on shared episodes (an "arena" rating, 1000 + 400 log10).
Stdlib only.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path


def mcnemar(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def load(dirs, split):
    res = defaultdict(dict)   # name -> {(seed, episode): row}
    cond = {}
    dec = defaultdict(lambda: [0, 0, 0.0])  # name -> [decisions, invalid, service sum]
    for d in dirs:
        for f in Path(d).expanduser().glob("*/*/episodes.csv"):
            name, run = f.parent.parent.name, f.parent.name
            sp, _, s = run.rpartition("_s")
            if sp != split:
                continue
            for r in csv.DictReader(open(f, encoding="utf-8")):
                res[name][(int(s), r["episode"])] = r
                cond[name] = r.get("condition", "")
            dj = f.parent / "decisions.jsonl"
            if dj.exists():
                for line in open(dj, encoding="utf-8"):
                    x = json.loads(line)
                    dec[name][0] += 1
                    dec[name][1] += 0 if x.get("valid") else 1
                    dec[name][2] += x.get("service_time") or 0.0
    return res, dec, cond


def bradley_terry(res, names, iters=300):
    wins = defaultdict(float)
    games = defaultdict(float)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            for k in set(res[a]) & set(res[b]):
                sa, sb = res[a][k]["success"] == "True", res[b][k]["success"] == "True"
                if sa == sb:
                    wins[(a, b)] += 0.5
                    wins[(b, a)] += 0.5
                else:
                    wins[(a, b) if sa else (b, a)] += 1
                games[(a, b)] += 1
                games[(b, a)] += 1
    p = {n: 1.0 for n in names}
    for _ in range(iters):
        new = {}
        for a in names:
            w = sum(wins[(a, b)] for b in names if b != a) + 0.5
            den = sum(games[(a, b)] / (p[a] + p[b]) for b in names if b != a and games[(a, b)]) + 1.0 / (p[a] + 1.0)
            new[a] = w / den
        g = math.exp(sum(math.log(v) for v in new.values()) / len(new))
        p = {k: v / g for k, v in new.items()}
    return {n: 1000 + 400 * math.log10(p[n]) for n in names}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--base", default="T00_a0")
    ap.add_argument("--split", default="val")
    ap.add_argument("--csv", default="")
    ap.add_argument("--render-defect", action="store_true", help="mark image runs (vlm) as made with the defective build")
    a = ap.parse_args()
    res, dec, cond = load(a.dirs, a.split)
    names = sorted(res)
    if not names:
        print("no results")
        return 1
    bt = bradley_terry(res, names)
    rows = []
    base = res.get(a.base, {})
    for n in names:
        eps = res[n]
        cnt = lambda k: sum(r[k] == "True" for r in eps.values())
        shared = set(eps) & set(base)
        w = sum(1 for k in shared if eps[k]["success"] == "True" and base[k]["success"] != "True")
        l = sum(1 for k in shared if eps[k]["success"] != "True" and base[k]["success"] == "True")
        d = dec.get(n, [0, 0, 0.0])
        rows.append({"name": n, "seeds": len({s for s, _ in eps}), "n": len(eps), "success": cnt("success"),
                     "rate": round(cnt("success") / max(1, len(eps)), 3), "caught": cnt("caught"), "timeout": cnt("timeout"),
                     f"vs_{a.base}": f"+{w}/-{l}", "p": round(mcnemar(w, l), 3), "bt": round(bt[n]),
                     "invalid": f"{d[1]}/{d[0]}", "sec_per_call": round(d[2] / max(1, d[0]), 2),
                     # 11/30: the Linux build before 4090111 renders no floor / walls / ceiling in planner images
                     "note": "render-defect" if cond.get(n) == "vlm" and a.render_defect else ""})
    rows.sort(key=lambda r: (-r["rate"], -r["bt"]))
    keys = list(rows[0])
    widths = {k: max(len(k), *(len(str(r[k])) for r in rows)) for k in keys}
    print("  ".join(k.ljust(widths[k]) for k in keys))
    for r in rows:
        print("  ".join(str(r[k]).ljust(widths[k]) for k in keys))
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

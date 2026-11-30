#!/usr/bin/env python3
"""Skill diagnosis per candidate (11/30): danger response, hiding, route finding.

    python3 scripts/arena/arena_skills.py ~/arena/runs/R1 [more dirs] [--split val] [--names T21,T03]

Scoring only: the simulator's hidden / clear_path flags in the logged request are used here as ground truth to
grade the planner's choices. They are never part of a planner's input.

  hide@alert   share of decisions while the human is alert that chose HIDE
  evade@hand   share of decisions while the hand moves that chose EVADE
  hid_ok       chosen HIDE spots that really were hidden (base: share of hidden spots among those offered)
  mv@timeout   share of decisions right after a timed-out command that chose MOVE_TO
  mv_clear     chosen MOVE_TO points with a clear straight path from the mosquito (base likewise)
  appr_to      APPROACH commands that ended in a timeout (of those with a known ending)
  same_after_to  after an APPROACH timeout, the same skin was chosen again
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path


def pct(a, b):
    return f"{100 * a // b:3d}%" if b else "  - "


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--split", default="val")
    ap.add_argument("--names", default="")
    a = ap.parse_args()
    want = set(a.names.split(",")) if a.names else None
    S = defaultdict(lambda: defaultdict(int))
    for d in a.dirs:
        for f in Path(d).expanduser().glob("*/*/decisions.jsonl"):
            name, run = f.parent.parent.name, f.parent.name
            if run.rpartition("_s")[0] != a.split or (want and name not in want):
                continue
            s = S[name]
            eps = list(csv.DictReader(open(f.parent / "episodes.csv", encoding="utf-8")))
            s["n"] += len(eps)
            for k in ("success", "caught", "timeout"):
                s[k] += sum(e[k] == "True" for e in eps)
            by = defaultdict(list)
            for line in open(f, encoding="utf-8"):
                x = json.loads(line)
                by[x["episode"]].append(x)
            for lst in by.values():
                lst.sort(key=lambda x: x["decision"])
                for i, x in enumerate(lst):
                    ev = x.get("events") or []
                    cmd = x.get("command") or {}
                    sg, tg = cmd.get("subgoal"), cmd.get("target")
                    instr = x.get("instruction") or ""
                    alert, hand = "경계 중" in instr.split("\n")[1] if "\n" in instr else False, "손: 움직이는 중" in instr
                    cands = {c["id"]: c for c in x.get("candidates") or []}
                    s["dec"] += 1
                    if hand:
                        s["hand"] += 1
                        s["hand_evade"] += sg == "EVADE"
                    elif alert:
                        s["alert"] += 1
                        s["alert_hide"] += sg == "HIDE"
                    if "subgoal_timeout" in ev and not alert and not hand:
                        s["to"] += 1
                        s["to_mv"] += sg == "MOVE_TO"
                        prev = (x.get("current_command") or {})
                        if prev.get("subgoal") == "APPROACH":
                            s["to_appr"] += 1
                            s["to_same"] += sg == "APPROACH" and tg == prev.get("target")
                    if sg == "HIDE" and tg in cands:
                        s["hide"] += 1
                        s["hide_ok"] += bool(cands[tg].get("hidden"))
                        s["hide_base_n"] += len(cands)
                        s["hide_base"] += sum(bool(c.get("hidden")) for c in cands.values())
                    if sg == "MOVE_TO" and tg in cands:
                        s["mv"] += 1
                        s["mv_ok"] += bool(cands[tg].get("clear_path"))
                        s["mv_base_n"] += len(cands)
                        s["mv_base"] += sum(bool(c.get("clear_path")) for c in cands.values())
                    if sg == "APPROACH" and i + 1 < len(lst):
                        nev = lst[i + 1].get("events") or []
                        if "subgoal_timeout" in nev or "subgoal_achieved" in nev:
                            s["appr_end"] += 1
                            s["appr_to"] += "subgoal_timeout" in nev
    rows = sorted(S.items(), key=lambda kv: -kv[1]["success"] / max(1, kv[1]["n"]))
    print(f"{'name':26s} {'succ':>7s} {'caught':>6s} {'t/o':>4s} | {'hide@alert':>10s} {'evade@hand':>10s} | "
          f"{'hid_ok(base)':>13s} {'#hide':>5s} | {'mv@timeout':>10s} {'mv_clear(base)':>14s} {'#mv':>4s} | {'appr_to':>7s} {'same_after_to':>13s}")
    for n, s in rows:
        print(f"{n:26s} {s['success']:3d}/{s['n']:<3d} {s['caught']:6d} {s['timeout']:4d} | "
              f"{pct(s['alert_hide'], s['alert']):>10s} {pct(s['hand_evade'], s['hand']):>10s} | "
              f"{pct(s['hide_ok'], s['hide'])}({pct(s['hide_base'], s['hide_base_n']).strip()})".rjust(13) + f" {s['hide']:5d} | "
              f"{pct(s['to_mv'], s['to']):>10s} " + f"{pct(s['mv_ok'], s['mv'])}({pct(s['mv_base'], s['mv_base_n']).strip()})".rjust(14) +
              f" {s['mv']:4d} | {pct(s['appr_to'], s['appr_end']):>7s} {pct(s['to_same'], s['to_appr']):>13s}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

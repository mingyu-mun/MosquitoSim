#!/usr/bin/env python3
"""Self-experience memory for the arena (11/30): what followed the planner's own choices in earlier runs.

    python3 scripts/arena/build_memory.py RUN_DIR [RUN_DIR ...] --out memory_ko.txt [--lang ko|en]

Reads decisions.jsonl (with the masked view) of VLM runs on a split that is NOT the evaluation split
(e.g. familiar). Only the planner's own observations are used: the situation it saw, the command it chose,
described by attributes it can read in its instruction (body part of the skin; height of the point), and what
it observed next (fed, human became alert, hand moved, command timed out, arrived). No oracle fields.

The text lists, per situation, each kind of command with how often each thing followed, most useful first.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

SITS = ("calm", "after_alert", "stuck", "alert", "hand")
SIT = {"ko": {"calm": "사람이 평온할 때", "after_alert": "경계가 막 끝났을 때", "stuck": "직전 지시가 시간 초과됐을 때",
              "alert": "사람이 경계 중일 때", "hand": "손이 움직일 때"},
       "en": {"calm": "Human calm", "after_alert": "Alert just ended", "stuck": "Last command timed out",
              "alert": "Human alert", "hand": "Hand moving"}}
OUT = {"ko": {"fed": "흡혈 성공", "alert": "사람이 경계 시작", "hand": "손이 움직임", "timeout": "시간 초과(못 닿음)",
              "arrived": "도착", "calm": "경계 끝남", "caught": "잡힘", "other": "기타"},
       "en": {"fed": "fed", "alert": "human became alert", "hand": "hand moved", "timeout": "timed out (not reached)",
              "arrived": "arrived", "calm": "alert ended", "caught": "caught", "other": "other"}}
SKIN_EN = {"머리": "head", "왼팔": "left arm", "오른팔": "right arm", "왼쪽 종아리": "left calf", "오른쪽 종아리": "right calf"}


def situation(x: dict) -> str:
    v, ev = x["view"], x.get("events") or []
    if v.get("hand_active"):
        return "hand"
    if v.get("alert"):
        return "alert"
    if "subgoal_timeout" in ev:
        return "stuck"
    if "alert_end" in ev:
        return "after_alert"
    return "calm"


def action(x: dict, lang: str):
    c, v = x.get("command"), x["view"]
    if not c:
        return None
    sg, t = c["subgoal"], c.get("target")
    if sg == "EVADE":
        return "EVADE"
    if sg == "APPROACH":
        nm = {s["id"]: s["name"] for s in v["skins"]}.get(t)
        if nm is None:
            return None
        return f"APPROACH({SKIN_EN.get(nm, nm) if lang == 'en' else nm})"
    p = {q["id"]: q for q in v["candidates"]}.get(t)
    if p is None:
        return None
    hi = p["height"] > 1.2
    if lang == "en":
        return f"{sg}({'high point, 1.5 m or more' if hi else 'low point, 1 m or less'})"
    return f"{sg}({'높은 지점, 1.5m 이상' if hi else '낮은 지점, 1m 이하'})"


def outcome(lst, i, end: str) -> str:
    if i + 1 >= len(lst):
        return {"success": "fed", "caught": "caught"}.get(end, "timeout")
    ev = lst[i + 1].get("events") or []
    for key, name in (("hand_active", "hand"), ("alert_start", "alert"), ("subgoal_timeout", "timeout"),
                      ("subgoal_achieved", "arrived"), ("alert_end", "calm")):
        if key in ev:
            return name
    return "other"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lang", default="ko")
    ap.add_argument("--min-n", type=int, default=8)
    ap.add_argument("--top", type=int, default=6, help="commands listed per situation")
    a = ap.parse_args()
    import csv
    stats = defaultdict(Counter)
    for d in a.dirs:
        for f in Path(d).expanduser().glob("**/decisions.jsonl"):
            if f.parent.name.startswith(("vlm", "fixed", "nearest", "rule")):
                continue  # the copy inside eval/: the run folder has the same file
            epf = f.parent / "episodes.csv"
            if not epf.exists():
                continue
            ends = {r["episode"]: ("success" if r["success"] == "True" else "caught" if r["caught"] == "True" else "timeout")
                    for r in csv.DictReader(open(epf, encoding="utf-8"))}
            by = defaultdict(list)
            for line in open(f, encoding="utf-8"):
                x = json.loads(line)
                if x.get("view"):
                    by[x["episode"]].append(x)
            for e, lst in by.items():
                if e not in ends:
                    continue
                lst.sort(key=lambda x: x["decision"])
                for i, x in enumerate(lst):
                    act = action(x, a.lang)
                    if act:
                        stats[(situation(x), act)][outcome(lst, i, ends[e])] += 1
    L = a.lang
    lines = []
    for sit in SITS:
        rows = [(act, c) for (s, act), c in stats.items() if s == sit and sum(c.values()) >= a.min_n]
        if not rows:
            continue
        # most useful first: fed, then arrived / alert ended, minus what goes wrong
        score = lambda c: (c["fed"] + 0.3 * (c["arrived"] + c["calm"]) - 0.5 * (c["hand"] + c["caught"])) / sum(c.values())
        rows.sort(key=lambda r: -score(r[1]))
        lines.append(f"[{SIT[L][sit]}]")
        for act, c in rows[:a.top]:
            n = sum(c.values())
            parts = [f"{OUT[L][k]} {100 * v // n}%" for k, v in c.most_common(3) if 100 * v // n >= 5]
            lines.append(f"- {act}: " + ", ".join(parts) + (f" ({n}번)" if L == "ko" else f" ({n} times)"))
    head = ("다른 방들에서 내가 직접 고른 지시와 바로 뒤에 일어난 일이다. 좋은 결과가 많았던 선택을 고르고, 나쁜 결과가 많았던 선택은 피한다."
            if L == "ko" else
            "Commands I chose myself in other rooms and what happened right after. Prefer choices that often went well; avoid those that often went wrong.")
    text = head + "\n" + "\n".join(lines) + "\n"
    Path(a.out).expanduser().write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

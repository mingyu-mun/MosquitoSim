#!/usr/bin/env python3
"""Self-experience memory for the arena (11/30): what followed the planner's own choices in earlier runs.

    python3 scripts/arena/build_memory.py RUN_DIR [RUN_DIR ...] --out memory_ko.txt [--lang ko|en]

Reads decisions.jsonl (with the masked view, logged since the arena change) and episodes.csv of runs on a split
that is NOT the evaluation split (e.g. familiar). Only the planner's own observations and outcomes are used:
the situation it saw, the command it chose (described by attributes in the view: nearest skin, distance from the
head, height), and how the episode ended (success / caught / timeout) or whether the command was completed next.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

SIT_KO = {"calm": "평온할 때", "after_alert": "경계가 끝난 직후", "stuck": "직전 지시가 시간 초과된 직후",
          "alert": "사람이 경계 중일 때", "hand": "손이 움직일 때"}
SIT_EN = {"calm": "while calm", "after_alert": "right after an alert ended", "stuck": "right after a command timed out",
          "alert": "while the human is alert", "hand": "while the hand moves"}


def situation(d: dict) -> str:
    v, ev = d["view"], d.get("events") or []
    if v.get("hand_active"):
        return "hand"
    if v.get("alert"):
        return "alert"
    if "subgoal_timeout" in ev:
        return "stuck"
    if "alert_end" in ev:
        return "after_alert"
    return "calm"


def action(d: dict, lang: str) -> str | None:
    c, v = d.get("command"), d["view"]
    if not c:
        return None
    sg, t = c["subgoal"], c.get("target")
    ko = lang == "ko"
    if sg == "EVADE":
        return "EVADE"
    if sg == "APPROACH":
        skins = [s for s in v["skins"] if not s.get("failed")] or v["skins"]
        near = min(skins, key=lambda s: s["dist"])["id"]
        cur = (v.get("current_command") or {}).get("target")
        if t == near:
            return "APPROACH 가장 가까운 피부" if ko else "APPROACH the nearest skin"
        if t == cur:
            return "APPROACH 직전과 같은 피부" if ko else "APPROACH the same skin as before"
        return "APPROACH 다른 피부" if ko else "APPROACH another skin"
    pts = {p["id"]: p for p in v["candidates"]}
    p = pts.get(t)
    if not p:
        return None
    far = p["head_dist"] >= 2.0
    low = p["height"] <= 1.0
    close = p["dist"] <= 1.5
    if ko:
        return f"{sg} (머리에서 {'2m 이상' if far else '2m 미만'}, 높이 {'1m 이하' if low else '1m 초과'}, 모기에서 {'1.5m 이내' if close else '1.5m 넘게'})"
    return f"{sg} ({'>=2 m' if far else '<2 m'} from the head, {'low <=1 m' if low else 'high >1 m'}, {'<=1.5 m' if close else '>1.5 m'} from the mosquito)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lang", default="ko")
    ap.add_argument("--min-n", type=int, default=6)
    a = ap.parse_args()
    stats = defaultdict(lambda: [0, 0, 0, 0])  # n, success, caught, completed-next
    for d in a.dirs:
        for f in Path(d).expanduser().glob("**/decisions.jsonl"):
            epf = f.parent / "episodes.csv"
            if not epf.exists():
                continue
            ep = {r["episode"]: r for r in csv.DictReader(open(epf, encoding="utf-8"))}
            decs = [json.loads(l) for l in open(f, encoding="utf-8")]
            by_ep = defaultdict(list)
            for x in decs:
                if x.get("view"):
                    by_ep[x["episode"]].append(x)
            for e, lst in by_ep.items():
                if e not in ep:
                    continue
                lst.sort(key=lambda x: x["decision"])
                for i, x in enumerate(lst):
                    act = action(x, a.lang)
                    if not act:
                        continue
                    k = (situation(x), act)
                    s = stats[k]
                    s[0] += 1
                    s[1] += ep[e]["success"] == "True"
                    s[2] += ep[e]["caught"] == "True"
                    nxt = lst[i + 1]["events"] if i + 1 < len(lst) else []
                    s[3] += "subgoal_achieved" in (nxt or [])
    sit_names = SIT_KO if a.lang == "ko" else SIT_EN
    lines = []
    for sit in ("calm", "after_alert", "stuck", "alert", "hand"):
        rows = [(act, s) for (st, act), s in stats.items() if st == sit and s[0] >= a.min_n]
        if not rows:
            continue
        rows.sort(key=lambda r: -r[1][1] / r[1][0])
        lines.append(f"- {sit_names[sit]}:")
        for act, s in rows[:5]:
            n, w, c, done = s
            if a.lang == "ko":
                lines.append(f"  {act} → 이후 성공 {100 * w // n}%, 잡힘 {100 * c // n}%, 다음에 지시 완료 {100 * done // n}% ({n}번)")
            else:
                lines.append(f"  {act} -> later success {100 * w // n}%, caught {100 * c // n}%, completed next {100 * done // n}% ({n} times)")
    head = ("내가 다른 방들에서 직접 고른 지시와 그 뒤의 결과다. 성공률이 높았던 선택을 참고한다:" if a.lang == "ko"
            else "My own earlier choices in other rooms and what followed. Prefer choices that led to success:")
    Path(a.out).write_text(head + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    print(head)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

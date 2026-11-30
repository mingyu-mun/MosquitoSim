"""Experience memory for the planner (11/29): the planner's own past decisions, retrieved by situation.

No rules are written. Every decision of earlier VLM runs is stored with the situation it was taken in, the action
by room-independent attributes (body part, high / low spot, ...), what happened right after and how the episode
ended. When the planner decides, the server shows it, for the same situation in OTHER rooms, the actions that
most often led to a meal and the action that most often went wrong, each with how many times. Self-improvement
comes from the memory growing with every run (after ExpeL / Synapse; abstractions are not stored).

Only what the planner saw is used: its instruction text, its own commands, the events and the results that
followed. Privileged fields (hidden, reachable, another planner's command) are never read.

  memory.py build --out memory.json [--runs <eval dir> ...]   (default: every results/compare/*/eval/vlm__* run)
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import situations as S  # noqa: E402
from runs import f, load, result, state_of  # noqa: E402

LAST_STEPS = 3          # the last decisions of an episode that ended in a meal count as having led to it
CAUGHT_WITHIN = 10.0    # s: a catch this soon after a decision counts against it


def signature(e: dict) -> str:
    """Action group: the subgoal and its first attribute (APPROACH(왼팔), HIDE(높은 곳), EVADE)."""
    return e["subgoal"] + (f"({e['attrs'][0]})" if e["attrs"] else "")


def entries_of(run: Path) -> List[dict]:
    episodes, decisions = load(run)
    out = []
    for ep, ds in decisions.items():
        e = episodes[ep]
        res, end = result(e), f(e.get("sim_time"))
        for i, d in enumerate(ds):
            cmd = d.get("command") or {}
            if cmd.get("subgoal") not in S.SUBGOALS:
                continue
            v = S.view_of(d.get("instruction"))
            key = S.canonical(S.situation_tags(d, v))
            if not key:
                continue
            after, dt = S.after(ds, i, e)
            t = f(d.get("sim_time"))
            nxt = ds[i + 1] if i + 1 < len(ds) else None
            landed_next = (nxt is not None and "모기: 착지 중" in (nxt.get("instruction") or "")) or \
                          (nxt is None and res == "success")
            out.append({
                "run": run.parent.parent.name, "room": int(f(e.get("room"), -1)), "episode": ep.split("/")[-1],
                "t": round(t, 1), "situation": key, "state": state_of(d.get("instruction") or ""),
                "subgoal": cmd["subgoal"], "attrs": S.target_attrs(cmd, v), "action": S.describe_action(cmd, v),
                "after": after, "after_s": round(dt, 1), "landed_next": landed_next, "result": res,
                "to_meal": res == "success" and i >= len(ds) - LAST_STEPS,
                "went_wrong": (res == "caught" and end - t <= CAUGHT_WITHIN) or after == "손 움직임"})
    return out


def find_runs(root: Path) -> List[Path]:
    """Every planner-model run on the val rooms (VLM or text only since 11/30; with or without rules or memory, any
    image size) that has a result table.
    Runs on other splits (new rooms) are never put in the memory, so they stay unseen."""
    found = []
    for p in sorted(glob.glob(str(root / "results" / "compare" / "*" / "eval" / "vlm*__val__*"))):
        p = Path(p)
        if (p / "decisions.jsonl").exists() and ((p / "episodes.csv").exists() or (p / "episodes_partial.csv").exists()):
            found.append(p)
    return found


class Memory:
    def __init__(self, entries: List[dict]) -> None:
        self.entries = entries
        self.by_key: Dict[str, List[dict]] = collections.defaultdict(list)
        for e in entries:
            self.by_key[e["situation"]].append(e)

    @staticmethod
    def load(path: Path) -> "Memory":
        return Memory(json.loads(Path(path).read_text(encoding="utf-8"))["entries"])

    def _pool(self, key: str, room: Optional[int]) -> Tuple[str, List[dict]]:
        pool = [e for e in self.by_key.get(key, []) if e["room"] != room]
        if any(e["to_meal"] for e in pool):
            return key, pool
        main = key.split(" + ")[0]   # fall back to the triggering event alone
        pool = [e for k, es in self.by_key.items() if k.split(" + ")[0] == main for e in es if e["room"] != room]
        return main, pool

    def retrieve(self, instruction: str, context: dict, k_good: int = 2, k_bad: int = 1, mode: str = "count",
                 exclude_room: bool = True) -> Tuple[str, dict]:
        """(text block to put before the instruction, what was shown). Empty text when nothing fits.
        mode "count": the actions that most often led to a meal (11/29 first runs).
        mode "risk": actions tried at least MIN_TRIED times, ranked by how often they led to a meal minus how often
        they went wrong; every line shows both counts.
        exclude_room: leave out the same room's experience (val rooms); off for rooms the memory never saw."""
        if mode == "risk":
            return self._retrieve_risk(instruction, context, k_good, k_bad, exclude_room)
        v = S.view_of(instruction)
        d = {"events": context.get("events") or [], "current_command": context.get("current_command") or {}}
        key = S.canonical(S.situation_tags(d, v))
        if not key:
            return "", {}
        room = int(f(context.get("room"), -1)) if exclude_room else None
        used_key, pool = self._pool(key, room)
        tried = collections.Counter(signature(e) for e in pool)
        good = collections.defaultdict(list)
        bad = collections.defaultdict(list)
        for e in pool:
            if e["to_meal"]:
                good[signature(e)].append(e)
            elif e["went_wrong"]:
                bad[signature(e)].append(e)
        if not good and not bad:
            return "", {"situation": key}
        lines = [f"[내 과거 경험: 지금과 같은 상황({used_key})에서, 다른 방에서 내가 한 결정]"]
        shown = {"situation": key, "used": used_key, "good": [], "bad": []}
        for sig, es in sorted(good.items(), key=lambda kv: (-len(kv[1]), -len(kv[1]) / tried[kv[0]], kv[0]))[:k_good]:
            e = es[0]
            lines.append(f"- {sig}: {tried[sig]}번 중 {len(es)}번 흡혈 성공으로 이어짐. 예: {e['state']} → {e['action']} → "
                         f"{e['after_s']:.1f}초 뒤 {e['after']}, 결국 흡혈 성공")
            shown["good"].append({"sig": sig, "n": len(es), "tried": tried[sig],
                                  "example": f"{e['run']}/{e['episode']}@{e['t']}"})
        for sig, es in sorted(bad.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:k_bad]:
            e = es[0]
            lines.append(f"- {sig}: {tried[sig]}번 중 {len(es)}번 잘못됨(손 움직임이나 곧 잡힘). 예: {e['state']} → "
                         f"{e['action']} → {e['after_s']:.1f}초 뒤 {e['after']}" + (", 곧 잡힘" if e["result"] == "caught" else ""))
            shown["bad"].append({"sig": sig, "n": len(es), "tried": tried[sig],
                                 "example": f"{e['run']}/{e['episode']}@{e['t']}"})
        lines.append("피부와 후보 번호는 방마다 다르다. 지금 목록에서 같은 종류의 대상(부위, 높이, 거리)을 고른다.")
        return "\n".join(lines) + "\n\n", shown


MIN_TRIED = 5


def _key_of(instruction: str, context: dict) -> str:
    v = S.view_of(instruction)
    d = {"events": context.get("events") or [], "current_command": context.get("current_command") or {}}
    return S.canonical(S.situation_tags(d, v))


def _retrieve_risk(self, instruction, context, k_good, k_bad, exclude_room):
    key = _key_of(instruction, context)
    if not key:
        return "", {}
    room = int(f(context.get("room"), -1)) if exclude_room else None
    used_key, pool = self._pool(key, room)
    by = collections.defaultdict(list)
    for e in pool:
        by[signature(e)].append(e)
    stats = {sig: (len(es), sum(e["to_meal"] for e in es), sum(e["went_wrong"] for e in es)) for sig, es in by.items()}
    enough = {s: v for s, v in stats.items() if v[0] >= MIN_TRIED} or stats
    if not enough or not any(v[1] or v[2] for v in enough.values()):
        return "", {"situation": key}
    rate = lambda v: (v[1] - v[2]) / v[0]
    good = sorted((s for s in enough if enough[s][1]), key=lambda s: (-rate(enough[s]), -enough[s][0]))[:k_good]
    bad = sorted((s for s in enough if enough[s][2] and s not in good),
                 key=lambda s: (-(enough[s][2] / enough[s][0]), -enough[s][0]))[:k_bad]
    lines = [f"[내 과거 경험: 지금과 같은 상황({used_key})에서, 다른 방에서 내가 한 행동과 그 결과]"]
    shown = {"situation": key, "used": used_key, "mode": "risk", "good": [], "bad": []}
    for tag, sigs in (("good", good), ("bad", bad)):
        for sig in sigs:
            n, meal, wrong = enough[sig]
            ex = next((e for e in by[sig] if (e["to_meal"] if tag == "good" else e["went_wrong"])), by[sig][0])
            lines.append(f"- {sig}: {n}번 중 흡혈 성공으로 이어짐 {meal}번, 잘못됨(손 움직임이나 곧 잡힘) {wrong}번. "
                         f"예: {ex['state']} → {ex['action']} → {ex['after_s']:.1f}초 뒤 {ex['after']}")
            shown[tag].append({"sig": sig, "tried": n, "meal": meal, "wrong": wrong,
                               "example": f"{ex['run']}/{ex['episode']}@{ex['t']}"})
    lines.append("피부와 후보 번호는 방마다 다르다. 지금 목록에서 같은 종류의 대상(부위, 높이, 거리)을 고른다.")
    return "\n".join(lines) + "\n\n", shown


Memory._retrieve_risk = _retrieve_risk


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", required=True)
    b.add_argument("--runs", nargs="*", default=None, help="eval dirs; default: every VLM run under results/compare")
    b.add_argument("--root", default=str(Path(__file__).resolve().parents[2]))
    args = ap.parse_args()
    runs = [Path(r) for r in args.runs] if args.runs else find_runs(Path(args.root))
    entries = []
    for r in runs:
        es = entries_of(r)
        entries += es
        print(f"{r.parent.parent.name}/{r.name}: {len(es)} decisions, "
              f"{sum(e['to_meal'] for e in es)} led to a meal, {sum(e['went_wrong'] for e in es)} went wrong")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"runs": [str(r) for r in runs], "entries": entries}, ensure_ascii=False),
                              encoding="utf-8")
    m = Memory(entries)
    print(f"\n{len(entries)} decisions from {len(runs)} runs -> {args.out}")
    for k, es in sorted(m.by_key.items(), key=lambda kv: -len(kv[1]))[:12]:
        g = collections.Counter(signature(e) for e in es if e["to_meal"])
        print(f"  [{k}] {len(es)}: to a meal {dict(g.most_common(3))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Input probe (11/30): which part of the new planner input makes the VLM hide at the start? No simulation.

Replays states of a run with the new input (collision_event=1, top_view=1) under variants of that input and counts
the action each situation calls for (as in probe_decision.py):
  start (calm)  -> APPROACH or MOVE_TO      alert_start -> HIDE      hand -> EVADE
  alert_end     -> APPROACH or MOVE_TO      collision   -> MOVE_TO or APPROACH (not hiding from nobody)
Variants:
  as_run      the instruction and both images as sent
  no_event    without the [방금 일어난 일] line
  mosq_only   only the mosquito view
  top_only    only the top view
  no_img      no images (the image-free prompt)
  calm_fact   as_run + "사람은 아직 모기가 있는 줄 모른다." when the human is calm (a fact of the simulator: a calm
              human has not noticed the mosquito)

  python planner_server/probe_input.py --run <...>/eval/vlm__val__p1s1__fixed0 --model models/Qwen3-VL-4B-Instruct \
      --out results/probe_input/<time>
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from mosquitosim.prompt import FIVE_VIEWS, NOIMG_NOTE, SYSTEM_PROMPT, TWO_VIEWS  # noqa: E402
from probe_decision import Model, subgoal_of  # noqa: E402

ONE_MOSQ = "이미지는 1장이다. 모기 시점: 피부 ID(S1~S5, 하늘색)와 후보 지점 ID(P1~P8, 노란색)가 표시되어 있다."
ONE_TOP = "이미지는 1장이다. 위에서 내려다본 방: 모기(M, 빨강), 사람 머리(H, 흰색), 후보 지점(P, 노란색)이 표시되어 있다."
CALM = "사람은 아직 모기가 있는 줄 모른다."
EXPECTED = {"start": {"APPROACH", "MOVE_TO"}, "alert_start": {"HIDE"}, "hand": {"EVADE"},
            "alert_end": {"APPROACH", "MOVE_TO"}, "collision": {"MOVE_TO", "APPROACH"}}
VARIANTS = ["as_run", "no_event", "mosq_only", "top_only", "no_img", "calm_fact",
            # round 2 (11/30): which combination brings back APPROACH at a calm start
            "plain_txt", "ne_nolegend", "ne_mosq", "threat_event", "threat_event_txt"]
THREATS = ("사람의 손이 움직이기 시작했다.", "사람이 경계를 시작했다.")


def situation(d):
    ev = [e.get("type") if isinstance(e, dict) else e for e in d.get("events") or []]
    if "hand_active" in ev:
        return "hand"
    if "alert_start" in ev:
        return "alert_start"
    if "collision" in ev:
        return "collision"
    if ev == ["alert_end"]:
        return "alert_end"
    if int(d.get("decision", -1)) == 0:
        return "start"
    return None


def _drop(instr: str, prefix: str) -> str:
    return "\n".join(l for l in instr.splitlines() if not l.startswith(prefix))


def build(d: dict, variant: str):
    instr = d["instruction"]
    imgs = list(d["images"])
    # round 2
    if variant in ("plain_txt", "ne_nolegend", "ne_mosq"):
        instr = _drop(instr, "[방금 일어난 일]")
    if variant in ("threat_event", "threat_event_txt"):
        lines = instr.splitlines()
        for i, l in enumerate(lines):
            if l.startswith("[방금 일어난 일]"):
                kept = [t for t in THREATS if t in l]
                lines[i] = "[방금 일어난 일] " + " ".join(kept) if kept else None
        instr = "\n".join(l for l in lines if l is not None)
    if variant == "ne_nolegend":
        instr = _drop(instr, "이미지:")
        return SYSTEM_PROMPT.replace(FIVE_VIEWS, TWO_VIEWS), [{"type": "image", "image": p} for p in imgs] + \
            [{"type": "text", "text": instr}]
    if variant == "ne_mosq":
        instr = _drop(instr, "이미지:")
        return SYSTEM_PROMPT.replace(FIVE_VIEWS, ONE_MOSQ), [{"type": "image", "image": imgs[0]}, {"type": "text", "text": instr}]
    if variant in ("plain_txt", "threat_event_txt"):
        instr = _drop(instr, "이미지:")
        return SYSTEM_PROMPT, [{"type": "text", "text": NOIMG_NOTE + "\n" + instr}]
    if variant == "no_event":
        instr = "\n".join(l for l in instr.splitlines() if not l.startswith("[방금 일어난 일]"))
    if variant == "calm_fact" and "평온" in instr:
        lines = instr.splitlines()
        i = next((k for k, l in enumerate(lines) if l.startswith("[방금 일어난 일]")), None)
        if i is None:
            lines.insert(1, "[방금 일어난 일] " + CALM)
        else:
            lines[i] += " " + CALM
        instr = "\n".join(lines)
    system = SYSTEM_PROMPT.replace(FIVE_VIEWS, TWO_VIEWS)
    if variant == "mosq_only":
        imgs, system = imgs[:1], SYSTEM_PROMPT.replace(FIVE_VIEWS, ONE_MOSQ)
    elif variant == "top_only":
        imgs, system = imgs[1:], SYSTEM_PROMPT.replace(FIVE_VIEWS, ONE_TOP)
    elif variant == "no_img":
        instr = "\n".join(l for l in instr.splitlines() if not l.startswith("이미지:"))
        imgs, system, instr = [], SYSTEM_PROMPT, NOIMG_NOTE + "\n" + instr
    content = [{"type": "image", "image": p} for p in imgs] + [{"type": "text", "text": instr}]
    return system, content


def table(rows):
    sits = list(EXPECTED)
    vs = [v for v in ["logged"] + VARIANTS if any(r["variant"] == v for r in rows)]
    out = ["share of the expected action (n)", "variant    " + "".join(f"{s:>16s}" for s in sits) + "   all"]
    for v in vs:
        cells, hit, tot = [], 0, 0
        for s in sits:
            rs = [r for r in rows if r["variant"] == v and r["situation"] == s]
            h = sum(1 for r in rs if r["subgoal"] in EXPECTED[s])
            hit, tot = hit + h, tot + len(rs)
            cells.append(f"{(h / len(rs) if rs else 0):>10.0%} ({len(rs):2d})")
        out.append(f"{v:10s} " + "".join(cells) + f"   {hit / max(1, tot):.0%}")
    out.append("")
    for v in vs:
        for s in sits:
            c = collections.Counter(r["subgoal"] or "invalid" for r in rows if r["variant"] == v and r["situation"] == s)
            if c:
                out.append(f"{v:10s} {s:12s} " + ", ".join(f"{k} {n}" for k, n in c.most_common()))
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--model", default="Qwen/Qwen3-VL-4B-Instruct")
    ap.add_argument("--out", required=True)
    ap.add_argument("--per", default="start=24,collision=20,alert_start=12,alert_end=12,hand=8")
    ap.add_argument("--variants", default=",".join(VARIANTS[:6]))
    args = ap.parse_args()
    per = {k: int(v) for k, v in (x.split("=") for x in args.per.split(","))}
    pool = collections.defaultdict(list)
    for line in open(Path(args.run) / "decisions.jsonl", encoding="utf-8"):
        d = json.loads(line)
        s = situation(d)
        if s and d.get("images") and len(d["images"]) == 2:
            pool[s].append(d)
    rng = random.Random(1)
    sts = []
    for s, xs in sorted(pool.items()):
        rng.shuffle(xs)
        sts += [(s, d) for d in xs[: per.get(s, 0)]]
    variants = [v for v in args.variants.split(",") if v in VARIANTS]
    print(f"{len(sts)} states {dict(collections.Counter(s for s, _ in sts))} x {variants}", flush=True)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    model = Model(args.model)
    rows = [{"variant": "logged", "situation": s, "subgoal": (d.get("command") or {}).get("subgoal")} for s, d in sts]
    t0 = time.time()
    with open(out / "answers.jsonl", "w", encoding="utf-8") as fh:
        for k, (s, d) in enumerate(sts):
            for v in variants:
                system, content = build(d, v)
                text = model(system, content, 64)
                sg = subgoal_of(text)
                rows.append({"variant": v, "situation": s, "subgoal": sg})
                fh.write(json.dumps({"variant": v, "situation": s, "episode": d["episode"], "decision": d["decision"],
                                     "logged": (d.get("command") or {}).get("subgoal"), "text": text, "subgoal": sg},
                                    ensure_ascii=False) + "\n")
                fh.flush()
            print(f"[{k + 1}/{len(sts)}] {s} " + " ".join(f"{r['variant']}={r['subgoal']}" for r in rows[-len(variants):])
                  + f"  ({time.time() - t0:.0f}s)", flush=True)
            if (k + 1) % 20 == 0:
                print(table(rows), flush=True)
    summary = table(rows)
    (out / "summary.txt").write_text(summary + "\n", encoding="utf-8")
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

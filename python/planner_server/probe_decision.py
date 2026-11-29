"""Decision probe (11/30): does the planner model pick the action the situation calls for? No simulation.

Saved planner states (same images and text the VLM got) are answered again under several prompts, and each answer
is compared with the action the situation plainly calls for:
  episode start, skin in a straight line           -> APPROACH
  episode start, every skin blocked (route_hops!=0) -> MOVE_TO        (route_hops is a simulator label, scoring only)
  alert start                                       -> HIDE
  alert end                                         -> APPROACH or MOVE_TO
  hand moving                                       -> EVADE
Variants:
  base_img     the planner prompt as run (images, JSON only)
  base_txt     the image-free prompt as run
  reason_img   images, think in a few sentences first, then JSON
  env_img      images + how the environment works (the human, the hand, the flight), JSON only
  env_reason   both
  abstract     no state at all: "the human has just become alert; which command?" (one call per situation)
The environment text states facts of the simulator only (what the human does, what the low-level flight can do),
no advice on which command to pick. It is a diagnosis; whether it may go into the benchmark prompt is a separate
decision.

  python planner_server/probe_decision.py --run <val VLM eval folder> <new_room VLM eval folder> \
      --model models/Qwen3-VL-4B-Instruct --out results/probe_decision/<time>
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import random
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from mosquitosim.prompt import NOIMG_NOTE, SYSTEM_PROMPT  # noqa: E402

JSON_ONLY = "설명 없이 JSON 한 줄만 출력한다."
assert SYSTEM_PROMPT.rstrip().endswith(JSON_ONLY)
BASE = SYSTEM_PROMPT.rstrip()[: -len(JSON_ONLY)].rstrip()
REASON = ("먼저 지금 상황이 어떤지, 각 지시를 고르면 어떻게 될지 2~4문장으로 생각한다. "
          "그다음 마지막 줄에 JSON 한 줄을 출력한다.")
ENV = (
    "[환경이 움직이는 방식]\n"
    "- 사람은 평소 방 안을 걷는다. 모기가 머리 0.5 m 안에서 윙윙거리거나 피부를 물면 '경계'를 시작한다. "
    "평온한 사람도 얼굴 앞 2 m 안에서 모기를 보면 경계를 시작한다.\n"
    "- 경계 중인 사람은 멈춰 서서 소리 난 쪽으로 돌아보고, 고개를 좌우로 돌리며 모기를 찾는다. 시선 앞 60° 안에 "
    "모기가 있고 사이를 가리는 물체가 없으면 모기를 발견한다. 발견하면 경계가 처음부터 다시 시작되고, "
    "모기가 손이 닿는 거리(약 0.9 m) 안에 있으면 손으로 친다. 맞으면 모기는 잡힌다.\n"
    "- 모기를 발견하지 못하면 경계는 몇 초 뒤 끝나고, 사람은 다시 평온해진다.\n"
    "- 하위 비행은 APPROACH와 MOVE_TO에서 목표를 향해 직선으로만 난다. 사이에 벽·칸막이·가구가 있으면 그 앞에서 "
    "막혀 도착하지 못한다. HIDE만 장애물을 돌아서 간다. EVADE는 손에서 반대쪽으로 멀어진다."
)
VARIANTS = {
    "base_img": dict(images=True, system=SYSTEM_PROMPT, tokens=64),
    "base_txt": dict(images=False, system=SYSTEM_PROMPT, tokens=64),
    "reason_img": dict(images=True, system=BASE + "\n" + REASON, tokens=400),
    "env_img": dict(images=True, system=SYSTEM_PROMPT + "\n\n" + ENV, tokens=64),
    "env_reason": dict(images=True, system=BASE + "\n\n" + ENV + "\n\n" + REASON, tokens=400),
}
ABSTRACT = {
    "start_visible": "에피소드가 막 시작됐다. 사람은 평온하고, 모기에서 피부까지 직선으로 막힌 곳이 없다.",
    "start_blocked": "에피소드가 막 시작됐다. 사람은 평온하지만, 모기와 사람 사이를 칸막이가 막고 있어 피부까지 직선으로 갈 수 없다.",
    "alert_start": "사람이 방금 경계를 시작했다. 모기는 사람에게서 1.5 m 떨어져 날고 있다.",
    "alert_end": "사람의 경계가 방금 끝나 다시 평온해졌다. 모기는 숨어 있다.",
    "hand": "사람의 손이 모기를 향해 움직이고 있다. 손까지 0.6 m.",
}
EXPECTED = {"start_visible": {"APPROACH"}, "start_blocked": {"MOVE_TO"}, "alert_start": {"HIDE"},
            "alert_end": {"APPROACH", "MOVE_TO"}, "hand": {"EVADE"}}
_JSON = re.compile(r"\{[^{}]*\}", re.S)


def subgoal_of(text: str):
    for m in reversed(_JSON.findall(text or "")):
        try:
            d = json.loads(m)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict) and isinstance(d.get("subgoal"), str):
            return d["subgoal"].strip().upper()
    return None


def events_of(d) -> list:
    return [e.get("type") if isinstance(e, dict) else e for e in d.get("events") or []]


def situation(d, hops: int):
    ev = events_of(d)
    if int(d.get("decision", -1)) == 0:
        return "start_visible" if hops == 0 else "start_blocked"
    if "hand_active" in ev:
        return "hand"
    if ev == ["alert_start"]:
        return "alert_start"
    if ev == ["alert_end"]:
        return "alert_end"
    return None


def states(runs, per: dict, seed: int = 1):
    rng = random.Random(seed)
    pool = collections.defaultdict(list)
    for run in runs:
        run = Path(run)
        eps = {}
        for name in ("episodes.csv", "episodes_partial.csv"):
            if (run / name).exists():
                eps = {r["episode"]: r for r in csv.DictReader(open(run / name, encoding="utf-8-sig"))}
                break
        for line in open(run / "decisions.jsonl", encoding="utf-8"):
            d = json.loads(line)
            if d["episode"] not in eps or not d.get("images") or "[내 과거 경험" in d["instruction"]:
                continue
            hops = int(float(eps[d["episode"]].get("route_hops") or 0))
            s = situation(d, hops)
            if s:
                logged = (d.get("command") or {}).get("subgoal")
                pool[(run.name, s)].append({"situation": s, "run": run.name, "episode": d["episode"],
                                            "decision": d.get("decision"), "instruction": d["instruction"],
                                            "images": d["images"], "logged": logged})
    out = []
    for (run, s), xs in sorted(pool.items()):
        rng.shuffle(xs)
        out += xs[: per.get(s, 0)]
    return out


class Model:
    def __init__(self, model: str) -> None:
        from backends import TransformersBackend
        self.be = TransformersBackend(model, attn="sdpa")

    def __call__(self, system: str, content: list, max_new_tokens: int) -> str:
        be = self.be
        msgs = [{"role": "system", "content": [{"type": "text", "text": system}]}, {"role": "user", "content": content}]
        inputs = be.processor.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True, return_dict=True,
                                                  return_tensors="pt").to(be.net.device)
        with be.torch.inference_mode():
            out = be.net.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
        return be.processor.batch_decode(out[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0].strip()


def ask(model, st: dict, variant: str) -> str:
    v = VARIANTS[variant]
    content = [{"type": "image", "image": p} for p in st["images"]] if v["images"] else []
    text = st["instruction"] if v["images"] else NOIMG_NOTE + "\n" + st["instruction"]
    content.append({"type": "text", "text": text})
    return model(v["system"], content, v["tokens"])


def table(rows: list) -> str:
    sits = list(EXPECTED)
    variants = [v for v in ["abstract", "abstract_env"] + list(VARIANTS) + ["logged"]
                if any(r["variant"] == v for r in rows)]
    lines = ["share of the expected action (n), then the full split", "variant      " +
             "".join(f"{s:>16s}" for s in sits) + "   all"]
    for v in variants:
        cells, hit, tot = [], 0, 0
        for s in sits:
            rs = [r for r in rows if r["variant"] == v and r["situation"] == s]
            h = sum(1 for r in rs if r["subgoal"] in EXPECTED[s])
            hit += h
            tot += len(rs)
            cells.append(f"{(h / len(rs) if rs else 0):>10.0%} ({len(rs):2d})")
        lines.append(f"{v:12s} " + "".join(cells) + f"   {hit / max(1, tot):.0%}")
    lines.append("")
    for v in variants:
        for s in sits:
            c = collections.Counter(r["subgoal"] or "invalid" for r in rows if r["variant"] == v and r["situation"] == s)
            if c:
                lines.append(f"{v:12s} {s:14s} " + ", ".join(f"{k} {n}" for k, n in c.most_common()))
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, nargs="+", help="VLM eval folders (decisions.jsonl with images)")
    ap.add_argument("--model", default="Qwen/Qwen3-VL-4B-Instruct")
    ap.add_argument("--out", required=True)
    ap.add_argument("--variants", default=",".join(VARIANTS))
    ap.add_argument("--per", default="start_visible=6,start_blocked=12,alert_start=8,alert_end=6,hand=6",
                    help="states per situation and run")
    args = ap.parse_args()
    per = {k: int(v) for k, v in (x.split("=") for x in args.per.split(","))}
    sts = states(args.run, per)
    variants = [v for v in args.variants.split(",") if v in VARIANTS]
    print(f"{len(sts)} states {dict(collections.Counter(s['situation'] for s in sts))} x {variants} + abstract",
          flush=True)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    model = Model(args.model)
    rows = [{"variant": "logged", "situation": s["situation"], "subgoal": s["logged"]} for s in sts]
    t0 = time.time()
    with open(out / "answers.jsonl", "w", encoding="utf-8") as fh:
        # abstract questions: the situation in one sentence, no images, no state
        for s, line in ABSTRACT.items():
            for v, system in (("abstract", SYSTEM_PROMPT), ("abstract_env", SYSTEM_PROMPT + "\n\n" + ENV)):
                text = model(system, [{"type": "text", "text": "[상황] " + line + "\n[출력] 지시 하나를 JSON으로."}], 64)
                sg = subgoal_of(text)
                rows.append({"variant": v, "situation": s, "subgoal": sg})
                fh.write(json.dumps({"variant": v, "situation": s, "text": text, "subgoal": sg}, ensure_ascii=False)
                         + "\n")
                print(f"{v} {s}: {sg}", flush=True)
        for k, st in enumerate(sts):
            for v in variants:
                t = time.time()
                text = ask(model, st, v)
                sg = subgoal_of(text)
                rows.append({"variant": v, "situation": st["situation"], "subgoal": sg})
                fh.write(json.dumps({"variant": v, "situation": st["situation"], "run": st["run"],
                                     "episode": st["episode"], "decision": st["decision"], "logged": st["logged"],
                                     "text": text, "subgoal": sg}, ensure_ascii=False) + "\n")
                fh.flush()
                print(f"[{k + 1}/{len(sts)}] {st['situation']} {v}: {sg} ({time.time() - t:.1f}s)", flush=True)
            if (k + 1) % 10 == 0:
                print(table(rows), flush=True)
                print(f"elapsed {time.time() - t0:.0f}s", flush=True)
    summary = table(rows)
    (out / "summary.txt").write_text(summary + "\n", encoding="utf-8")
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

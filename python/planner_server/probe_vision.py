"""Vision probe (11/30): does the planner model see what the decision needs? No simulation, no decisions.

The same model looks at saved planner states (first decision of every episode) and answers three questions about
the scene. The answers are scored against the simulator's own labels, which are used only for scoring:
  reach        candidate points the mosquito can fly to in a straight line     (candidates[].reachable)
  hidden       candidate points the person cannot see                           (candidates[].hidden)
  skin_direct  is at least one skin reachable in a straight line from M        (episodes.csv route_hops == 0)
Variants:
  direct_all   5 images, answer only (like the planner prompt)
  reason_all   5 images, describe each image first, then answer
  direct_over  4 overview images only, answer only
  direct_txt   no images (what the text alone gives)
Scores: balanced accuracy (mean of the hit rate on true items and on false items); 0.5 is guessing.

  python planner_server/probe_vision.py --run <...>/eval/vlm__new_room__p1s1__fixed0 \
      --model models/Qwen3-VL-4B-Instruct --out results/probe_vision/<time>
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

SYSTEM = (
    "너는 모기 시뮬레이터의 장면을 보고 질문에 답한다. 이미지는 모기 시점 1장과 방 네 모서리에서 본 전경 4장이다. "
    "전경에는 모기의 현재 위치가 빨간 M으로 표시되어 있다. 피부 ID(S1~S5)는 하늘색, 후보 지점 ID(P1~P8)는 노란색이다."
)
SYSTEM_TXT = "너는 모기 시뮬레이터의 장면을 글로 된 설명만 보고 질문에 답한다. 이미지는 주어지지 않는다."

QUESTIONS = (
    "[질문]\n"
    "1. reach: 모기(M)가 지금 위치에서 벽·칸막이·가구에 막히지 않고 직선으로 날아갈 수 있는 후보 지점을 모두 고른다.\n"
    "2. hidden: 사람의 눈에 보이지 않는(벽·가구 뒤에 가려진) 후보 지점을 모두 고른다.\n"
    "3. skin_direct: 모기(M)에서 피부 S1~S5 중 하나라도 벽·칸막이·가구에 막히지 않고 직선으로 날아갈 수 있으면 true, "
    "모두 막혀 있으면 false.\n"
)
FORMAT = '{"reach": ["P1", ...], "hidden": ["P2", ...], "skin_direct": true}'
DIRECT = "설명 없이 다음 형식의 JSON 한 줄만 출력한다:\n" + FORMAT
REASON = ("먼저 이미지마다 M, 사람, 벽·칸막이·가구, 각 후보 지점이 어디에 있는지 짧게 설명한다(10문장 이내). "
          "그다음 마지막 줄에 다음 형식의 JSON 한 줄을 출력한다:\n" + FORMAT)

VARIANTS = {
    "direct_all": dict(images="all", ask=DIRECT, tokens=120),
    "reason_all": dict(images="all", ask=REASON, tokens=700),
    "direct_over": dict(images="over", ask=DIRECT, tokens=120),
    "direct_txt": dict(images="none", ask=DIRECT, tokens=120),
}
_JSON = re.compile(r"\{[^{}]*\}", re.S)


def scene_text(instruction: str) -> str:
    """The planner's situation text without its output section."""
    return instruction.split("[출력]")[0].strip()


def parse(text: str):
    for m in reversed(_JSON.findall(text)):
        try:
            d = json.loads(m)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict):
            return d
    return None


def states(run: Path):
    eps = {}
    for name in ("episodes.csv", "episodes_partial.csv"):
        if (run / name).exists():
            eps = {r["episode"]: r for r in csv.DictReader(open(run / name, encoding="utf-8-sig"))}
            break
    out = []
    for line in open(run / "decisions.jsonl", encoding="utf-8"):
        d = json.loads(line)
        if int(d.get("decision", -1)) != 0 or d["episode"] not in eps or not d.get("images"):
            continue
        cands = [c for c in d.get("candidates") or [] if c.get("id")]
        hops = int(float(eps[d["episode"]].get("route_hops") or 0))
        out.append({"episode": d["episode"], "room": d.get("room"), "instruction": d["instruction"],
                    "images": d["images"],
                    "reach": {c["id"] for c in cands if c.get("reachable")},
                    "hidden": {c["id"] for c in cands if c.get("hidden")},
                    "ids": [c["id"] for c in cands],
                    "skin_direct": hops == 0})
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
    imgs = st["images"] if v["images"] == "all" else st["images"][1:] if v["images"] == "over" else []
    content = [{"type": "image", "image": p} for p in imgs]
    content.append({"type": "text", "text": scene_text(st["instruction"]) + "\n\n" + QUESTIONS + "\n" + v["ask"]})
    return model(SYSTEM if imgs else SYSTEM_TXT, content, v["tokens"])


def ids_of(x) -> set:
    if not isinstance(x, list):
        return set()
    return {str(i).strip().upper() for i in x}


def score(rows: list) -> str:
    """rows: dicts with variant, state and parsed answer. Balanced accuracy per question and variant."""
    lines = ["variant        n  parsed | reach bal.acc (said/true) | hidden bal.acc (said/true) | skin_direct bal.acc"]
    for variant in VARIANTS:
        rs = [r for r in rows if r["variant"] == variant]
        if not rs:
            continue
        ok = [r for r in rs if r["answer"] is not None]
        res = []
        for key in ("reach", "hidden"):
            tp = fn = tn = fp = said = true = 0
            for r in ok:
                got = ids_of(r["answer"].get(key))
                for i in r["state"]["ids"]:
                    t = i in r["state"][key]
                    g = i in got
                    said += g
                    true += t
                    tp += t and g
                    fn += t and not g
                    tn += (not t) and (not g)
                    fp += (not t) and g
            bal = 0.5 * (tp / max(1, tp + fn) + tn / max(1, tn + fp))
            res.append(f"{bal:.2f} ({said}/{true})")
        tp = fn = tn = fp = 0
        for r in ok:
            t = bool(r["state"]["skin_direct"])
            g = r["answer"].get("skin_direct") is True
            tp += t and g
            fn += t and not g
            tn += (not t) and (not g)
            fp += (not t) and g
        bal = 0.5 * (tp / max(1, tp + fn) + tn / max(1, tn + fp))
        res.append(f"{bal:.2f} (true {tp + fn}, said true {tp + fp})")
        lines.append(f"{variant:12s} {len(rs):3d} {len(ok):4d}    | {res[0]:26s}| {res[1]:27s}| {res[2]}")
    lines.append("balanced accuracy 0.5 = guessing, 1.0 = always right. (said/true) = items the model named / items "
                 "that are true.")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, nargs="+", help="eval folders with decisions.jsonl and images")
    ap.add_argument("--model", default="Qwen/Qwen3-VL-4B-Instruct")
    ap.add_argument("--out", required=True)
    ap.add_argument("--variants", default=",".join(VARIANTS))
    ap.add_argument("--limit", type=int, default=0, help="states per run (0 = all first decisions)")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sts = []
    for run in args.run:
        s = states(Path(run))
        sts += s[: args.limit] if args.limit else s
    variants = [v for v in args.variants.split(",") if v in VARIANTS]
    print(f"{len(sts)} states x {len(variants)} variants", flush=True)
    model = Model(args.model)
    rows = []
    t0 = time.time()
    with open(out / "answers.jsonl", "w", encoding="utf-8") as fh:
        for k, st in enumerate(sts):
            for v in variants:
                t = time.time()
                text = ask(model, st, v)
                ans = parse(text)
                rows.append({"variant": v, "state": st, "answer": ans})
                fh.write(json.dumps({"episode": st["episode"], "variant": v, "text": text, "answer": ans,
                                     "true": {"reach": sorted(st["reach"]), "hidden": sorted(st["hidden"]),
                                              "skin_direct": st["skin_direct"]}}, ensure_ascii=False) + "\n")
                fh.flush()
                print(f"[{k + 1}/{len(sts)}] {st['episode']} {v}: {time.time() - t:.1f}s "
                      f"{'ok' if ans is not None else 'NO JSON'}", flush=True)
            if (k + 1) % 8 == 0:
                print(score(rows), flush=True)
                print(f"elapsed {time.time() - t0:.0f}s", flush=True)
    summary = score(rows)
    (out / "summary.txt").write_text(summary + "\n", encoding="utf-8")
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

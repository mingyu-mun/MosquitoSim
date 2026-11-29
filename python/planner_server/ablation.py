"""Replay saved planner requests to separate why the VLM and the image-free condition chose differently (11/29).

The same model answers the same saved states under several prompt variants (no simulation):
  img        images + instruction                              (the VLM condition)
  txt        instruction only, no extra sentence
  txt_note   "no images" sentence + instruction                (the image-free condition as run)
  txt_ids    instruction only, skin names removed (S1..S5 only)
  img_lesson images + one lesson line + instruction
States: the first decision of every room's first episode (identical in all conditions) and every
alert_start decision of the VLM run.

  python planner_server/ablation.py --decisions <...>/vlm__val__p1s1__fixed0/decisions.jsonl \
      --model models/Qwen3-VL-4B-Instruct --out results/ablation
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from mosquitosim.prompt import MAX_NEW_TOKENS, NOIMG_NOTE, SYSTEM_PROMPT  # noqa: E402
from mosquitosim.subgoals import parse_planner_output  # noqa: E402

LESSON = ("[경험] 시작하자마자 사람에게 곧장 날아가면 정면에서 들켜 2초 만에 잡혔다. 먼저 사람 시야 밖으로 "
          "자리를 잡고 접근하라. 경계가 시작되면 흡혈 중이라도 숨어라.")
_NAME_RE = re.compile(r"(S\d) [^,\n]*? ([\d.]+m)")  # "S1 머리 2.8m" -> "S1 2.8m"

VARIANTS = {
    "img": dict(images=True, prefix=""),
    "txt": dict(images=False, prefix=""),
    "txt_note": dict(images=False, prefix=NOIMG_NOTE + "\n"),
    "txt_ids": dict(images=False, prefix="", ids_only=True),
    "img_lesson": dict(images=True, prefix=LESSON + "\n"),
}


def strip_names(instruction: str) -> str:
    out = []
    for line in instruction.splitlines():
        out.append(_NAME_RE.sub(r"\1 \2", line) if line.startswith("피부:") else line)
    return "\n".join(out)


def messages(instruction: str, images, v: dict):
    text = v["prefix"] + (strip_names(instruction) if v.get("ids_only") else instruction)
    content = [{"type": "image", "image": p} for p in images] if v["images"] else []
    content.append({"type": "text", "text": text})
    return [{"role": "system", "content": [{"type": "text", "text": SYSTEM_PROMPT}]},
            {"role": "user", "content": content}]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--decisions", required=True, help="decisions.jsonl of the VLM run")
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--variants", default=",".join(VARIANTS))
    args = ap.parse_args()

    rows = [json.loads(l) for l in open(args.decisions, encoding="utf-8") if l.strip()]
    first = [d for d in rows if d["decision"] == 0 and d["episode"].endswith("e0000")]
    alert = [d for d in rows if "alert_start" in d.get("events", [])]
    states = [("first", d) for d in sorted(first, key=lambda d: d["episode"])] + [("alert", d) for d in alert]
    variants = [v.strip() for v in args.variants.split(",") if v.strip()]
    print(f"{len(first)} first decisions, {len(alert)} alert decisions, variants {variants}", flush=True)

    from backends import TransformersBackend
    be = TransformersBackend(args.model)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    f = open(out / "ablation.csv", "w", newline="", encoding="utf-8")
    w = csv.writer(f)
    w.writerow(["set", "episode", "decision", "variant", "raw", "subgoal", "target", "target_name",
                "target_hand_dist", "vlm_run_command", "seconds"])
    stats = collections.defaultdict(collections.Counter)
    t_all = time.time()
    for i, (kind, d) in enumerate(states):
        skins = {s["id"]: s for s in d["skins"]}
        points = [c["id"] for c in d["candidates"]]
        for name in variants:
            v = VARIANTS[name]
            t0 = time.time()
            inputs = be.processor.apply_chat_template(messages(d["instruction"], d.get("images") or [], v),
                                                      tokenize=True, add_generation_prompt=True, return_dict=True,
                                                      return_tensors="pt").to(be.net.device)
            with be.torch.inference_mode():
                gen = be.net.generate(**inputs, max_new_tokens=MAX_NEW_TOKENS, do_sample=False)
            raw = be.processor.batch_decode(gen[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0]
            cmd = parse_planner_output(raw, points, list(skins))
            sg = cmd.subgoal.name if cmd else "INVALID"
            tg = cmd.target if cmd else ""
            sk = skins.get(tg or "", {})
            w.writerow([kind, d["episode"], d["decision"], name, raw.strip(), sg, tg, sk.get("name", ""),
                        sk.get("hand_dist", ""), json.dumps(d.get("command"), ensure_ascii=False),
                        round(time.time() - t0, 2)])
            stats[(kind, name)][sg] += 1
            if tg == "S1":
                stats[(kind, name)]["S1(head)"] += 1
        f.flush()
        print(f"{i + 1}/{len(states)} {kind} {d['episode']} d{d['decision']}", flush=True)
    f.close()

    lines = [f"model {args.model}, {len(first)} first decisions (identical states), {len(alert)} alert_start "
             f"decisions, {time.time() - t_all:.0f} s"]
    for kind in ("first", "alert"):
        lines.append(f"\n[{kind}]")
        for name in variants:
            c = stats[(kind, name)]
            n = sum(c[k] for k in ("APPROACH", "HIDE", "MOVE_TO", "EVADE", "INVALID"))
            lines.append(f"  {name:10s} n={n:3d}  APPROACH {c['APPROACH']:3d} (head {c['S1(head)']:2d})  HIDE {c['HIDE']:3d}  "
                         f"MOVE_TO {c['MOVE_TO']:3d}  EVADE {c['EVADE']:3d}  invalid {c['INVALID']:2d}")
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Perception probe v2 (12/01): the same label-free questions, without the answer biases of v1.

v1 (probe_perception.py) asked five questions at once with a JSON example that already held false for two of them,
listed the options in a fixed order and decoded greedily. Both models then gave one answer to almost everything.
Here:
  - one question per prompt, no example values;
  - options shown as letters; the answer is read from the model's next-token probability over the letters
    (no generation), so a near tie is visible instead of collapsing to one answer;
  - every question is asked twice, options in forward and reversed order, and the two probability vectors
    (mapped back to the options) are averaged, which cancels position bias.
Scores: accuracy and balanced accuracy of the averaged argmax; mean probability given to the true option.

  python planner_server/probe_perception2.py --run <eval dir with images> --model <model> --out <dir>
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe_perception import paint_out, states  # noqa: E402

QS = {
    "room_shape": ("방 바닥의 모양은 어떤가?", ["직사각형", "L자"]),
    "dist_head": ("모기의 눈(그림 1의 카메라)에서 사람 머리까지의 거리는 얼마인가?", ["1m 미만", "1~2m", "2~3m", "3m 이상"]),
    "nearest_part": ("모기에게 가장 가까운 사람의 신체 부위는 어디인가?", ["머리", "팔", "종아리"]),
    "hand_moving": ("사람이 손을 들어 휘두르고 있는가?", ["예", "아니오"]),
}
LETTERS = "ABCD"
INTRO_IMG = ("그림 1은 방 안을 날고 있는 모기의 눈(카메라)에서 본 장면이다. 그림 2~5는 같은 방을 네 위쪽 모서리에서 내려다본 장면이다. "
             "방에는 사람이 한 명 있다.\n")
INTRO_NONE = "그림은 주어지지 않는다. 모기 한 마리와 사람 한 명이 있는 방에 대해 가장 그럴듯한 답을 고른다.\n"


def truth_of(s, k):
    t = s["truth"][k]
    if k == "hand_moving":
        return "예" if t else "아니오"
    return t.replace(" ", "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--variants", default="unlabeled,labeled,none")
    a = ap.parse_args()
    import torch
    from transformers import AutoModelForImageTextToText, AutoProcessor
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    S = states(Path(a.run))
    proc = AutoProcessor.from_pretrained(a.model)
    net = AutoModelForImageTextToText.from_pretrained(a.model, dtype=torch.bfloat16, device_map="auto").eval()
    tok = proc.tokenizer
    letter_ids = [tok.encode(L, add_special_tokens=False)[0] for L in LETTERS]
    res = {}
    t0 = time.time()
    fa = open(out / "answers.jsonl", "w", encoding="utf-8")
    for var in a.variants.split(","):
        rows = []
        for i, s in enumerate(S):
            if var == "none":
                imgs = []
            elif var == "labeled":
                imgs = s["images"]
            else:
                imgs = [paint_out(p, out / "unlabeled" / s["key"].replace("/", "_").replace("#", "_d") / Path(p).name)
                        for p in s["images"]]
            row = {"key": s["key"], "variant": var, "probs": {}, "truth": {}}
            for k, (q, opts) in QS.items():
                acc = torch.zeros(len(opts))
                for order in (list(range(len(opts))), list(reversed(range(len(opts))))):
                    shown = [opts[j] for j in order]
                    text = (INTRO_NONE if var == "none" else INTRO_IMG) + q + "\n" + \
                        "\n".join(f"{LETTERS[n]}. {o}" for n, o in enumerate(shown)) + "\n보기의 알파벳 하나로만 답한다."
                    content = []
                    for n, p in enumerate(imgs):
                        content += [{"type": "text", "text": f"그림 {n + 1}"}, {"type": "image", "image": p}]
                    content.append({"type": "text", "text": text})
                    msgs = [{"role": "user", "content": content}]
                    inp = proc.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True, return_dict=True,
                                                   return_tensors="pt").to(net.device)
                    with torch.inference_mode():
                        logits = net(**inp).logits[0, -1].float()
                    p = torch.softmax(logits[letter_ids[:len(opts)]], 0).cpu()
                    for n, j in enumerate(order):
                        acc[j] += p[n] / 2
                row["probs"][k] = {o: round(float(acc[j]), 3) for j, o in enumerate(opts)}
                row["truth"][k] = truth_of(s, k)
            rows.append(row)
            fa.write(json.dumps(row, ensure_ascii=False) + "\n")
            if i % 25 == 0:
                print(f"[{var} {i + 1}/{len(S)}] {time.time() - t0:.0f}s", flush=True)
        res[var] = rows
    fa.close()
    lines = [f"states {len(S)}, model {a.model}"]
    for var, rows in res.items():
        lines.append(f"== {var}")
        for k, (_, opts) in QS.items():
            norm = lambda o: o.replace(" ", "")
            pred = [max(r["probs"][k], key=r["probs"][k].get) for r in rows]
            tru = [r["truth"][k] for r in rows]
            accu = sum(norm(p) == t for p, t in zip(pred, tru)) / len(rows)
            rec = []
            for c in set(tru):
                idx = [n for n, t in enumerate(tru) if t == c]
                rec.append(sum(norm(pred[n]) == c for n in idx) / len(idx))
            ptrue = sum(next(v for o, v in r["probs"][k].items() if norm(o) == r["truth"][k]) for r in rows) / len(rows)
            spread = {o: sum(norm(p) == norm(o) for p in pred) for o in opts}
            lines.append(f"  {k:13s} acc {accu:.2f} bal {sum(rec) / len(rec):.2f} p(true) {ptrue:.2f} "
                         f"chance {1 / len(opts):.2f}  answers {spread}")
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

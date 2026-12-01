"""Perception probe without labels (12/01): can the planner model see the scene at all?

The planner images carry S/P/M labels that are drawn on top of everything (no depth test) and overlap, so the
earlier vision probe (probe_vision.py) could not tell weak perception from misleading images. Here the labels are
painted out (their colours are masked and filled from the surrounding pixels) and the model answers questions whose
answers the simulator logs anyway and that need no IDs:

  room_shape    rectangular or L-shaped room              (episodes.csv room_type)
  dist_head     distance from the mosquito camera to the human's head, 4 bins   (view.skins 머리 dist)
  nearest_part  body part nearest to the mosquito: head / arm / calf            (view.skins min dist)
  hand_moving   is the human swinging a hand                                     (view.hand_active)
  landed        is the mosquito sitting on the skin                              (view.landed)

Variants: unlabeled (labels painted out), labeled (the planner images as they are), none (no images: the prior).
Scores: accuracy and balanced accuracy (mean recall over the classes present); chance is 1 / classes.

  python planner_server/probe_perception.py --run <eval dir with images> --model <model> --out <dir>
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import re
import time
from pathlib import Path

import numpy as np
from PIL import Image

DIST_BINS = ("1m 미만", "1~2m", "2~3m", "3m 이상")
PARTS = {"머리": "머리", "왼팔": "팔", "오른팔": "팔", "왼쪽 종아리": "종아리", "오른쪽 종아리": "종아리"}

SYSTEM = "너는 그림을 보고 장면에 대한 질문에 답한다."
INTRO_IMG = ("그림 1은 방 안을 날고 있는 모기의 눈(카메라)에서 본 장면이다. 그림 2~5는 같은 방을 네 위쪽 모서리에서 내려다본 장면이다. "
             "방에는 사람이 한 명 있다.\n")
INTRO_NONE = "그림은 주어지지 않는다. 방 안을 날고 있는 모기와 사람이 한 명 있는 방에 대해, 가장 그럴듯한 답을 고른다.\n"
QUESTIONS = (
    "[질문]\n"
    "1. room_shape: 방 바닥의 모양은? \"직사각형\" 또는 \"L자\"\n"
    "2. dist_head: 모기의 눈(그림 1의 카메라)에서 사람 머리까지의 거리는? \"1m 미만\", \"1~2m\", \"2~3m\", \"3m 이상\" 중 하나\n"
    "3. nearest_part: 모기에게 가장 가까운 사람의 신체 부위는? \"머리\", \"팔\", \"종아리\" 중 하나\n"
    "4. hand_moving: 사람이 손을 들어 휘두르고 있는가? true 또는 false\n"
    "5. landed: 모기가 사람 피부에 바로 붙어 앉아 있는가(그림 1이 피부에 맞닿아 있는가)? true 또는 false\n"
    "설명 없이 다음 형식의 JSON 한 줄만 출력한다:\n"
    '{"room_shape": "...", "dist_head": "...", "nearest_part": "...", "hand_moving": false, "landed": false}'
)
_JSON = re.compile(r"\{[^{}]*\}", re.S)


def label_mask(a: np.ndarray) -> np.ndarray:
    r, g, b = (a[..., i].astype(int) for i in range(3))
    yellow = (r > 170) & (g > 140) & (b < 90) & (r - b > 110)
    cyan = (r < 110) & (g > 150) & (b > 170)
    red = (r > 225) & (g < 75) & (b < 75)  # the M label; the red shirt is darker
    m = yellow | cyan | red
    # anti-aliased edges: grow the mask by two pixels
    for _ in range(2):
        g2 = m.copy()
        g2[1:] |= m[:-1]; g2[:-1] |= m[1:]; g2[:, 1:] |= m[:, :-1]; g2[:, :-1] |= m[:, 1:]
        m = g2
    return m


def paint_out(path: str, out: Path) -> str:
    """Fill the label pixels from their unmasked neighbours (simple diffusion inpainting)."""
    a = np.asarray(Image.open(path).convert("RGB")).astype(float)
    m = label_mask(a.astype(np.uint8))
    known = ~m
    img = a.copy()
    img[m] = 0
    for _ in range(60):
        if known.all():
            break
        acc = np.zeros_like(img)
        cnt = np.zeros(m.shape)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh_img = np.roll(img, (dy, dx), (0, 1))
            sh_k = np.roll(known, (dy, dx), (0, 1))
            acc += sh_img * sh_k[..., None]
            cnt += sh_k
        fill = (~known) & (cnt > 0)
        img[fill] = acc[fill] / cnt[fill][:, None]
        known = known | fill
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img.clip(0, 255).astype(np.uint8)).save(out)
    return str(out)


def states(run: Path) -> list:
    rooms = {r["episode"]: r["room_type"] for r in csv.DictReader(open(run / "episodes.csv", encoding="utf-8"))}
    out = []
    for line in open(run / "decisions.jsonl", encoding="utf-8"):
        d = json.loads(line)
        v, imgs = d.get("view"), d.get("images") or []
        if not v or len(imgs) < 5 or not all(Path(p).exists() for p in imgs[:5]) or d["episode"] not in rooms:
            continue
        sk = {s["name"]: s["dist"] for s in v["skins"]}
        head = sk.get("머리")
        if head is None:
            continue
        nearest = min(v["skins"], key=lambda s: s["dist"])["name"]
        bins = (1.0, 2.0, 3.0)
        out.append({
            "key": f"{d['episode']}#{d['decision']}", "images": imgs[:5],
            "truth": {"room_shape": "L자" if rooms[d["episode"]] == "LShape" else "직사각형",
                      "dist_head": DIST_BINS[sum(head >= b for b in bins)],
                      "nearest_part": PARTS.get(nearest, nearest),
                      "hand_moving": bool(v.get("hand_active")), "landed": bool(v.get("landed"))},
        })
    return out


def norm(k, v):
    if k in ("hand_moving", "landed"):
        return str(v).strip().lower() in ("true", "1", "yes", "예")
    return str(v).strip().replace(" ", "")


def score(rows, key):
    pairs = [(r["truth"][key], r["answer"].get(key)) for r in rows if r["answer"] is not None]
    if not pairs:
        return "-"
    t = [norm(key, a) for a, _ in pairs]
    p = [norm(key, b) if b is not None else None for _, b in pairs]
    acc = sum(x == y for x, y in zip(t, p)) / len(t)
    rec = []
    for c in set(t):
        idx = [i for i, x in enumerate(t) if x == c]
        rec.append(sum(p[i] == c for i in idx) / len(idx))
    dist = collections.Counter(t)
    return f"acc {acc:.2f} bal {sum(rec) / len(rec):.2f} (classes {len(dist)}: " + ", ".join(f"{k}={v}" for k, v in dist.most_common()) + ")"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--variants", default="unlabeled,labeled,none")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    import torch
    from transformers import AutoModelForImageTextToText, AutoProcessor
    run, out = Path(a.run), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    S = states(run)
    if a.limit:
        S = S[:a.limit]
    proc = AutoProcessor.from_pretrained(a.model)
    net = AutoModelForImageTextToText.from_pretrained(a.model, dtype=torch.bfloat16, device_map="auto").eval()
    results = {}
    t0 = time.time()
    with open(out / "answers.jsonl", "w", encoding="utf-8") as fa:
        for var in a.variants.split(","):
            rows = []
            for i, s in enumerate(S):
                if var == "none":
                    content = [{"type": "text", "text": INTRO_NONE + QUESTIONS}]
                else:
                    imgs = s["images"] if var == "labeled" else [
                        paint_out(p, out / "unlabeled" / s["key"].replace("/", "_").replace("#", "_d") / Path(p).name) for p in s["images"]]
                    content = []
                    for k, p in enumerate(imgs):
                        content.append({"type": "text", "text": f"그림 {k + 1}"})
                        content.append({"type": "image", "image": p})
                    content.append({"type": "text", "text": INTRO_IMG + QUESTIONS})
                msgs = [{"role": "system", "content": [{"type": "text", "text": SYSTEM}]}, {"role": "user", "content": content}]
                inp = proc.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True, return_dict=True,
                                               return_tensors="pt").to(net.device)
                with torch.inference_mode():
                    o = net.generate(**inp, max_new_tokens=96, do_sample=False)
                txt = proc.batch_decode(o[:, inp["input_ids"].shape[1]:], skip_special_tokens=True)[0]
                m = _JSON.findall(txt)
                try:
                    ans = json.loads(m[-1]) if m else None
                except json.JSONDecodeError:
                    ans = None
                rows.append({"key": s["key"], "truth": s["truth"], "answer": ans, "raw": txt})
                fa.write(json.dumps({"variant": var, **rows[-1]}, ensure_ascii=False) + "\n")
                if i % 25 == 0:
                    print(f"[{var} {i + 1}/{len(S)}] {time.time() - t0:.0f}s", flush=True)
            results[var] = rows
    lines = [f"states {len(S)}, model {a.model}"]
    for var, rows in results.items():
        parsed = sum(r["answer"] is not None for r in rows)
        lines.append(f"== {var} (parsed {parsed}/{len(rows)})")
        for k in ("room_shape", "dist_head", "nearest_part", "hand_moving", "landed"):
            lines.append(f"  {k:13s} {score(rows, k)}")
    lines.append("bal = mean recall over the true classes; chance is 1 / number of classes (0.5 for two).")
    (out / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

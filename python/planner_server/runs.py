"""Reading one evaluation run (episodes.csv + decisions.jsonl) and calling the planner model for text (11/29)."""
from __future__ import annotations

import collections
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def load(run: Path):
    """{episode: row of episodes.csv}, {episode: [decisions in order]}."""
    run = Path(run)
    # episodes.csv is written at the end; episodes_partial.csv as episodes finish (a run cut short keeps it)
    table = run / "episodes.csv" if (run / "episodes.csv").exists() else run / "episodes_partial.csv"
    episodes = {r["episode"]: r for r in csv.DictReader(open(table, encoding="utf-8"))}
    decisions = collections.defaultdict(list)
    for line in open(run / "decisions.jsonl", encoding="utf-8"):
        if line.strip():
            d = json.loads(line)
            if d["episode"] in episodes:
                decisions[d["episode"]].append(d)
    for v in decisions.values():
        v.sort(key=lambda d: d["decision"])
    return episodes, dict(decisions)


def f(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def result(e) -> str:
    return ("success" if e["success"] == "True" else "caught" if e["caught"] == "True"
            else "trapped" if e.get("trapped") == "True" else "timeout")


def state_of(instr: str) -> str:
    """The parts of the instruction that describe the moment (human, hand, mosquito, failed skins)."""
    parts = []
    m = re.search(r"사람: ([^\n.]*)", instr)
    if m:
        parts.append("사람 " + m.group(1))
    m = re.search(r"손: ([^\n]*?)\.?\n", instr)
    if m:
        parts.append("손 " + m.group(1))
    m = re.search(r"모기: ([^\n]*?)\.?\n", instr)
    if m:
        parts.append("모기 " + m.group(1))
    if "(착지 실패)" in instr:
        parts.append("착지 실패 표시된 피부 있음")
    return ", ".join(parts)


class Writer:
    """The planner's own model (text only, greedy) as a writer."""

    def __init__(self, model: str) -> None:
        from backends import TransformersBackend
        # 11/29: a long text prompt (several thousand tokens) spilled over 15 GB into shared GPU memory on the
        # work PC; ask for PyTorch's scaled-dot-product attention, whose memory-efficient kernel avoids building
        # the full attention matrix
        self.be = TransformersBackend(model, attn="sdpa")

    def __call__(self, system: str, user, max_new_tokens: int) -> str:
        """user: text, or a list of text strings and {"type": "image", "image": path} parts in order."""
        parts = [user] if isinstance(user, str) else user
        content = [p if isinstance(p, dict) else {"type": "text", "text": p} for p in parts]
        msgs = [{"role": "system", "content": [{"type": "text", "text": system}]},
                {"role": "user", "content": content}]
        be = self.be
        inputs = be.processor.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True, return_dict=True,
                                                  return_tensors="pt").to(be.net.device)
        print(f"prompt tokens: {inputs['input_ids'].shape[1]}", flush=True)
        with be.torch.inference_mode():
            out = be.net.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
        text = be.processor.batch_decode(out[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0].strip()
        if be.torch.cuda.is_available():
            print(f"GPU: {be.memory()}", flush=True)
            be.torch.cuda.empty_cache()
        return text

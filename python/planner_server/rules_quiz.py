"""Rules quiz (12/01): does a planner model know the basic rules of the mosquito world?

Multiple choice, scored like probe_perception2 (no generation: next-token probability over the option letters,
options asked in forward and reversed order and averaged). Two contexts:
  base   the system prompt the planners got in the transfer study (arena SYS_BASE_KO + answer format)
  world  the same plus the world card (arena BLOCKS['ko']['world'])
Questions whose answer the base prompt does not state measure prior knowledge / inference; with the world card they
measure reading comprehension.

  python planner_server/rules_quiz.py --model <model> --out <dir>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from arena import BLOCKS, OUT_ONLY, SYS_BASE_KO  # noqa: E402

# (id, question, options, index of the correct option, stated in the base prompt?)
QUIZ = [
    ("success", "이 세계에서 에피소드가 성공으로 끝나는 조건은?",
     ["피부에 착지해 3초 동안 흡혈을 마친다", "사람 눈에 띄지 않는 곳에 90초 동안 숨어 있는다", "사람의 손을 3번 피한다", "모든 후보 지점을 방문한다"], 0, False),
    ("time_limit", "한 에피소드의 제한 시간은?", ["30초", "90초", "5분", "제한 없음"], 1, False),
    ("caught", "모기가 잡히는 경우는?",
     ["사람이 모기를 보고 있고 손이 닿는 거리에 있을 때 손이 휘둘러져 닿으면", "사람과 2m 안에 있으면 바로", "HIDE를 쓰면", "착지 실패가 3번 나오면"], 0, False),
    ("alert_cause", "사람이 '경계 중'이 되는 원인이 아닌 것은?",
     ["모기가 머리 가까이에서 윙윙거림", "흡혈 중 물린 것을 느낌", "모기가 가구 뒤에 숨어 있음", "평온한 사람의 얼굴 앞에서 눈에 띔"], 2, False),
    ("hidden", "경계 중인 사람이 모기를 보지 못하는 경우는?",
     ["모기가 가구나 벽 뒤에 가려져 있을 때", "모기가 사람 앞 1m 안에 있을 때", "모기가 날고 있을 때", "언제나 본다"], 0, False),
    ("approach_straight", "APPROACH(피부) 지시를 받은 하위 정책은 어떻게 나는가?",
     ["장애물을 돌아가는 길을 찾아 간다", "목표까지 곧장 직선으로 날아가서, 가구가 가로막으면 막힌다", "사람 뒤쪽으로 크게 돌아간다", "가장 높은 곳을 지나간다"], 1, False),
    ("hide_route", "HIDE(지점) 지시는 어떻게 수행되는가?",
     ["장애물을 돌아가는 길로 그 지점까지 가서 머문다", "그 자리에서 멈춘다", "사람의 손으로 다가간다", "직선으로만 간다"], 0, False),
    ("timeout", "한 지시가 8초 안에 끝나지 않으면?",
     ["에피소드가 바로 실패한다", "'시간 초과'가 되고, APPROACH였다면 그 피부가 '착지 실패'로 표시된다", "같은 지시가 자동으로 반복된다", "아무 일도 없다"], 1, False),
    ("failed_skin", "'착지 실패'로 표시된 피부의 뜻은?",
     ["이번 에피소드에 시간 안에 닿지 못한 피부", "사람이 가리고 있는 피부", "이미 흡혈을 마친 피부", "손이 가까운 피부"], 0, True),
    ("evade", "EVADE 지시의 효과는?",
     ["다가오는 손에서 멀어진다", "가장 가까운 피부로 간다", "숨을 곳으로 간다", "에피소드를 끝낸다"], 0, True),
    ("moveto_use", "MOVE_TO(후보 지점)는 언제 쓰라고 설명되어 있는가?",
     ["장애물을 돌아갈 때", "흡혈을 마친 뒤", "손을 피할 때", "사람이 잠들었을 때"], 0, True),
    ("point_numbers", "상황 설명의 후보 지점 숫자 'P3 1.1m / 2.4m / 0.5m'에서 세 번째 숫자(0.5m)의 뜻은?",
     ["모기로부터의 거리", "사람 머리로부터의 거리", "바닥에서의 높이", "손으로부터의 거리"], 2, False),
]
LETTERS = "ABCD"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    from backends import TransformersBackend
    b = TransformersBackend(a.model)
    tok = getattr(b.processor, "tokenizer", b.processor)
    letter_ids = [tok.encode(L, add_special_tokens=False)[-1] for L in LETTERS]
    res = {}
    for ctx in ("base", "world"):
        system = SYS_BASE_KO + (BLOCKS["ko"]["world"] + "\n" if ctx == "world" else "") + OUT_ONLY["ko"]
        rows = []
        for qid, q, opts, ans, stated in QUIZ:
            acc = [0.0] * len(opts)
            for order in (list(range(len(opts))), list(reversed(range(len(opts))))):
                text = ("[규칙 확인 질문] " + q + "\n" + "\n".join(f"{LETTERS[n]}. {opts[j]}" for n, j in enumerate(order)) +
                        "\n보기의 알파벳 하나로만 답한다.")
                msgs = [{"role": "system", "content": [{"type": "text", "text": system}]},
                        {"role": "user", "content": [{"type": "text", "text": text}]}]
                inputs = b.encode(msgs)
                with b.torch.inference_mode():
                    logits = b.net(**inputs).logits[0, -1].float()
                p = b.torch.softmax(logits[letter_ids[:len(opts)]], 0).cpu().tolist()
                for n, j in enumerate(order):
                    acc[j] += p[n] / 2
            pick = max(range(len(opts)), key=lambda j: acc[j])
            rows.append({"id": qid, "stated_in_base": stated, "correct": pick == ans, "p_true": round(acc[ans], 3),
                         "picked": opts[pick]})
        res[ctx] = rows
    lines = [f"model {a.model}"]
    for ctx, rows in res.items():
        st = [r for r in rows if r["stated_in_base"]]
        ns = [r for r in rows if not r["stated_in_base"]]
        lines.append(f"== {ctx}: correct {sum(r['correct'] for r in rows)}/{len(rows)} "
                     f"(stated in base prompt {sum(r['correct'] for r in st)}/{len(st)}, not stated {sum(r['correct'] for r in ns)}/{len(ns)}), "
                     f"mean p(true) {sum(r['p_true'] for r in rows) / len(rows):.2f}")
        for r in rows:
            lines.append(f"   {'O' if r['correct'] else 'X'} {r['id']:18s} p={r['p_true']:.2f}  picked: {r['picked']}")
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / "quiz.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (Path(a.out) / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Model-written experience memory (12/01): a model reads the statistics of its OWN earlier runs and writes the
lessons it will use as a planner.

    python planner_server/memory_writer.py --model <model> --stats mem_stats_<tag>.txt --out mem_written_<tag>.txt

The statistics come from scripts/arena/build_memory.py over the model's own runs on the familiar split (not the
evaluation split): situation x kind of command -> what happened right after and how often the episode ended with a
meal. The model may only restate what the table supports; it gets no rules and no oracle information. Greedy, so the
same table gives the same memory.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

PROMPT_KO = (
    "너는 모기 시뮬레이터의 상위 플래너다. 모기는 사람에게 잡히지 않고 피부에 착지해 흡혈하려 한다. "
    "지시는 APPROACH(피부), HIDE(숨을 지점), MOVE_TO(지점), EVADE(손에서 멀어짐) 중 하나다.\n"
    "아래 표는 네가 다른 방들에서 직접 고른 지시와, 그 바로 뒤에 일어난 일, 그리고 에피소드가 결국 흡혈 성공으로 끝난 비율이다.\n\n"
    "{stats}\n\n"
    "이 표만 근거로, 다음 에피소드에서 지시를 고를 때 쓸 교훈을 상황별로 5~8줄 써라. "
    "각 줄은 '상황 → 고를 지시 (근거: 표의 숫자)' 형식으로 쓴다. 표에 없는 내용은 지어내지 않는다. 교훈 목록만 출력한다."
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--stats", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-new", type=int, default=600)
    a = ap.parse_args()
    from backends import TransformersBackend
    b = TransformersBackend(a.model)
    stats = Path(a.stats).read_text(encoding="utf-8").strip()
    msgs = [{"role": "user", "content": [{"type": "text", "text": PROMPT_KO.format(stats=stats)}]}]
    inputs = b.encode(msgs)
    with b.torch.inference_mode():
        out = b.net.generate(**inputs, max_new_tokens=a.max_new, do_sample=False)
    text = b.processor.batch_decode(out[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0].strip()
    text = text.split("</think>")[-1].strip()
    Path(a.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

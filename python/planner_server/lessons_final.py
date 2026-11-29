"""Final lessons step of lessons.py, in parts (11/29).

lessons.py asks for the final lessons in one prompt with all 48 reflections (about 22 KB); on a 12 GB GPU that
prompt ran out of memory in attention. This reuses the saved stats.json and reflections.jsonl of that run,
asks for lessons per group of reflections (same instructions as lessons.py), then merges the group lessons
in one short prompt. Same inputs as lessons.py (observable only); nothing new is read.

    python planner_server/lessons_final.py --out results/lessons/<time>/vlm --model models/Qwen3-VL-4B-Instruct
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import lessons as L  # noqa: E402

ASK = ("위 근거로 다음 실험에서 쓸 교훈을 최대 {n}개 쓴다. 형식(교훈마다):\n"
       "1. 상황: (언제 — 사람 상태, 손, 모기 상태, 경과 시간 등)\n"
       "   행동: (무엇을 하고 무엇을 하지 않는다)\n"
       "   근거: (해당 에피소드 ID 2개 이상과, 그렇게 했을 때와 안 했을 때의 결과)\n"
       "서로 겹치는 교훈은 합치고, 근거가 한두 에피소드뿐인 교훈은 '(근거 약함)'을 붙인다.")
MERGE_ASK = ("아래는 같은 실험의 에피소드를 몇 묶음으로 나눠 각각 정리한 교훈 목록이다. 집계와 이 목록만 근거로, "
             "겹치는 교훈은 합치고 서로 맞지 않는 교훈은 근거가 많은 쪽을 남겨 최종 교훈을 최대 {n}개 쓴다. "
             "형식은 위 목록과 같게 하고, 근거의 에피소드 ID는 목록에 있는 것만 쓴다.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="lessons.py output folder (stats.json, reflections.jsonl)")
    ap.add_argument("--model", required=True)
    ap.add_argument("--group", type=int, default=16, help="reflections per group")
    ap.add_argument("--max-lessons", type=int, default=8)
    args = ap.parse_args()
    out = Path(args.out)
    s = json.loads((out / "stats.json").read_text(encoding="utf-8"))
    refl = [json.loads(l) for l in (out / "reflections.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    write = L.Writer(args.model)
    head = f"[집계]\n{L.stats_text(s)}\n\n"
    parts, log = [], []
    for g in range(0, len(refl), args.group):
        chunk = refl[g:g + args.group]
        body = "\n".join(f"[{r['episode']}] {r['outcome']}\n{r['answer']}" for r in chunk)
        prompt = head + f"[에피소드별 반성 {g + 1}~{g + len(chunk)}번째]\n{body}\n\n" + ASK.format(n=args.max_lessons)
        t0 = time.time()
        ans = write(L.FINAL_SYSTEM, prompt, 900)
        parts.append(ans)
        log.append({"group": g // args.group + 1, "episodes": [r["episode"] for r in chunk], "prompt": prompt,
                    "answer": ans, "seconds": round(time.time() - t0, 1)})
        print(f"group {g // args.group + 1}: {len(chunk)} reflections ({log[-1]['seconds']} s)", flush=True)
    merge = head + "".join(f"[묶음 {i + 1}의 교훈]\n{p}\n\n" for i, p in enumerate(parts)) + MERGE_ASK.format(n=args.max_lessons)
    (out / "lessons_groups.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in log) + "\n",
                                              encoding="utf-8")
    (out / "lessons_prompt.txt").write_text(L.FINAL_SYSTEM + "\n\n" + merge + "\n", encoding="utf-8")
    t0 = time.time()
    lessons = write(L.FINAL_SYSTEM, merge, 1200)
    (out / "lessons.md").write_text(lessons + "\n", encoding="utf-8")
    episodes = {"x/" + r["episode"]: None for r in refl}
    chk = L.check(lessons, episodes)
    (out / "check.txt").write_text(chk + f"\n\n소요: 최종(묶음 {len(parts)}개 + 합치기) {time.time() - t0:.0f}초\n",
                                   encoding="utf-8")
    print("\n" + lessons + "\n\n" + chk, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

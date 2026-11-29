"""Lessons v2d (11/30): as v2, but conditions are written with the exact phrases of the instruction (at most 2),
because the 4B planner followed one-phrase rules but not multi-condition lessons. Needs the instruction line
"가장 가까운 피부: ..." (StateDescriber, 11/30).

Lessons v2: the planner model forms hypotheses from contrasting moments and checks them against its own record (11/30).

Why: lessons.py asks the model to explain whole episodes; the 4B model then mixed up cause and effect (for example
"EVADE got me caught" when the hand was already close) and wrote contradicting lessons. Here the model
  A  looks at pairs of moments with the same situation but a different choice and a different outcome right after,
     and writes one hypothesis plus the question that would check it (which situation, which choices to compare);
  B  gets the answer counted from the whole record (this script only counts what was asked) and keeps, edits or
     drops the hypothesis;
  C  merges the kept lessons into at most 4 one-line lessons.
Input is observable only, as in lessons.py: the instruction text the model saw, the command it chose, the events,
and the episode results. Never used: hidden / clear_path / reachable, per-skin hand distances, any other planner's
command.

    python planner_server/lessons_v2.py --run results/compare/<time>/eval/vlm__familiar__p1s1__fixed0 \
        --model models/Qwen3-VL-4B-Instruct --out results/lessons_v2/<time>/vlm
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

WINDOW = 5.0          # seconds after a decision that count as "right after"
MIN_N = 8             # fewer decisions than this for a choice: "표본 부족"
SUBGOALS = ("APPROACH", "HIDE", "MOVE_TO", "EVADE")
SUBGOAL_KO = {"APPROACH": "접근", "HIDE": "숨기", "MOVE_TO": "이동", "EVADE": "회피"}
KEYS = {"사람": ("걷는 중", "서 있음"), "경계": ("경계 중", "평온"), "손": ("움직임", "쉼"),
        "모기": ("착지", "비행"), "피부거리": ("<1m", "1~2m", ">2m")}
EVENT_KO = {"episode_start": "시작", "alert_start": "경계 시작", "alert_end": "경계 끝", "hand_active": "손이 움직임",
            "subgoal_timeout": "지시 시간 초과", "subgoal_achieved": "지시 달성", "hide_stale": "숨은 곳에서 경계 지속"}
LITERAL = {"사람": {"걷는 중": "'걷는 중'", "서 있음": "'서 있음'"},
           "경계": {"경계 중": "'경계 중'", "평온": "'평온'"},
           "손": {"움직임": "'손: 움직이는 중'", "쉼": "'손: 쉬는 중'"},
           "모기": {"착지": "'착지 중'", "비행": "'비행 중'"},
           "피부거리": {"<1m": "가장 가까운 피부 1m 미만", "1~2m": "가장 가까운 피부 1~2m", ">2m": "가장 가까운 피부 2m 이상"}}
PHRASES = [p for d in LITERAL.values() for p in d.values()]
MAX_COND = 2
_PLAIN = sorted({p.strip("'") for p in PHRASES if not p.startswith("가장")}, key=len, reverse=True)


def cond_count(text: str) -> int:
    """How many instruction phrases a lesson's condition part uses (quotes and '가/이' particles tolerated)."""
    t = text.replace("'", "").replace('"', "")
    n = len(re.findall(r"가장 가까운 피부\S*\s*(?:가\s*)?(?:1m 미만|1~2m|2m 이상)", t))
    t = re.sub(r"가장 가까운 피부\S*\s*(?:가\s*)?(?:1m 미만|1~2m|2m 이상)", " ", t)
    for p in _PLAIN:
        if p in t:
            n += 1
            t = t.replace(p, " ")
    return n
OUTCOMES = ("5초 안 잡힘", "5초 안 경계 시작", "다음 결정 때 지시 달성", "10초 안 흡혈 성공", "에피소드 성공")


# ---------------------------------------------------------------- observable features from the instruction text
def situation(ins: str) -> Dict[str, str]:
    m = re.search(r"피부: (.*)", ins)
    dists = [float(x) for x in re.findall(r"([\d.]+)m(?:\(|,|$)", m.group(1))] if m else []
    near = min(dists) if dists else 9.0
    return {
        "사람": "걷는 중" if "걷는 중" in ins else "서 있음",
        "경계": "경계 중" if "경계 중" in ins else "평온",
        "손": "움직임" if "손: 움직이는 중" in ins else "쉼",
        "모기": "착지" if "착지 중" in ins else "비행",
        "피부거리": "<1m" if near < 1.0 else "1~2m" if near < 2.0 else ">2m",
    }


def short_view(ins: str) -> str:
    """The instruction without the task line, the candidate list and the output format (kept short for pairs)."""
    keep = []
    for line in ins.splitlines():
        if line.startswith(("[과제]", "후보 지점", "[출력]", "{")):
            continue
        keep.append(line)
    return "\n".join(keep).strip()


def t_of(d: dict) -> float:
    """Episode time of the decision (requested_at runs on the room's clock across episodes, so it is not used)."""
    return float(d.get("sim_time") or 0.0)


# ---------------------------------------------------------------- record
class Record:
    def __init__(self, run: Path):
        import csv
        self.episodes = {r["episode"]: r for r in csv.DictReader(open(run / "episodes.csv", encoding="utf-8"))}
        by_ep = collections.defaultdict(list)
        for line in open(run / "decisions.jsonl", encoding="utf-8"):
            if line.strip():
                d = json.loads(line)
                if d["episode"] in self.episodes and d.get("command"):
                    by_ep[d["episode"]].append(d)
        self.rows = []
        for ep, ds in by_ep.items():
            ds.sort(key=lambda d: d["decision"])
            e = self.episodes[ep]
            end = float(e["sim_time"])
            caught, success = e["caught"] == "True", e["success"] == "True"
            for i, d in enumerate(ds):
                t = t_of(d)
                later = [x for x in ds[i + 1:] if t_of(x) - t <= WINDOW]
                nxt = ds[i + 1] if i + 1 < len(ds) else None
                out = {
                    "5초 안 잡힘": caught and end - t <= WINDOW,
                    "5초 안 경계 시작": any("alert_start" in (x.get("events") or []) for x in later),
                    "다음 결정 때 지시 달성": bool(nxt) and "subgoal_achieved" in (nxt.get("events") or []),
                    "10초 안 흡혈 성공": success and end - t <= 10.0,
                    "에피소드 성공": success,
                }
                after = []
                for x in ds[i + 1:]:
                    if t_of(x) - t > WINDOW:
                        break
                    ev = ", ".join(EVENT_KO.get(e, e) for e in x.get("events") or []) or "다음 결정"
                    after.append(f"{t_of(x) - t:.1f}초 뒤 {ev}")
                if end - t <= WINDOW:
                    after.append(f"{end - t:.1f}초 뒤 에피소드 끝: "
                                 + ("성공" if success else "잡힘" if caught else "시간 초과"))
                self.rows.append({"episode": ep.split("/")[-1], "t": t, "sit": situation(d["instruction"]),
                                  "view": short_view(d["instruction"]), "choice": d["command"]["subgoal"],
                                  "target": d["command"].get("target", ""), "out": out,
                                  "after": "; ".join(after) or "5초 안에 특별한 일 없음"})

    def label(self, r: dict) -> str:
        for k in ("5초 안 잡힘", "10초 안 흡혈 성공", "5초 안 경계 시작", "다음 결정 때 지시 달성"):
            if r["out"][k]:
                return k
        return "그 외"

    def query(self, sit: Dict[str, str], choices: List[str]) -> Tuple[str, dict]:
        """Counts for the asked situation (subset of keys) and choices; returns the text and the raw numbers."""
        rows = [r for r in self.rows if all(r["sit"].get(k) == v for k, v in sit.items())]
        lines, raw = [], {}
        for c in choices:
            rs = [r for r in rows if r["choice"] == c]
            n = len(rs)
            rates = {o: (sum(r["out"][o] for r in rs) / n if n else 0.0) for o in OUTCOMES}
            raw[c] = {"n": n, **{o: round(v, 3) for o, v in rates.items()}}
            if n < MIN_N:
                lines.append(f"- {c}({SUBGOAL_KO[c]}): {n}번 (표본 부족)")
            else:
                lines.append(f"- {c}({SUBGOAL_KO[c]}): {n}번 → " + ", ".join(f"{o} {100 * v:.0f}%" for o, v in rates.items()))
        cond = " 그리고 ".join(LITERAL[k][v] for k, v in sit.items()) or "모든 상황"
        return f"상황 [{cond}] (전체 {len(rows)}번 결정)\n" + "\n".join(lines), raw


def pick_pairs(rec: Record, k: int, seed: int = 1) -> List[Tuple[dict, dict]]:
    rng = random.Random(seed)
    groups = collections.defaultdict(list)
    for r in rec.rows:
        groups[tuple(sorted(r["sit"].items()))].append(r)
    cands = []
    for key, rs in groups.items():
        found = []
        for a in rs:
            for b in rs:
                if a is not b and a["choice"] < b["choice"] and rec.label(a) != rec.label(b):
                    found.append((a, b))
        rng.shuffle(found)
        cands.append(found[:2])
    pairs = [p for found in cands for p in found]
    rng.shuffle(pairs)
    # spread over situations first
    seen, out = set(), []
    for a, b in pairs:
        key = tuple(sorted(a["sit"].items()))
        if key not in seen:
            seen.add(key)
            out.append((a, b))
    for p in pairs:
        if len(out) >= k:
            break
        if p not in out:
            out.append(p)
    return out[:k]


# ---------------------------------------------------------------- prompts
SYSTEM = ("너는 모기 시뮬레이터 상위 플래너의 경험을 분석해 다음 판단에 쓸 교훈을 만든다. 플래너는 사람에게 잡히지 않고 피부에 "
          "착지해 3초 동안 흡혈하는 것이 목표이며 APPROACH(접근)·HIDE(숨기)·MOVE_TO(이동)·EVADE(회피) 중 하나를 고른다. "
          "기록에 있는 사실만 근거로 쓰고, 결과가 나빴다고 해서 그 직전 선택이 원인이라고 단정하지 않는다.")

ASK_A = ("위 두 순간은 상황이 같고 선택이 달랐다. 결과 차이가 선택 때문인지는 아직 모른다. 다음 판단에 쓸 수 있는 가설 하나를 세우고, "
         "그 가설을 전체 기록으로 확인할 질문을 쓴다. 질문의 상황에는 가설에 꼭 필요한 항목만 최대 2개 넣는다.\n"
         "형식(두 줄만):\n가설: (어떤 상황에서 무엇을 고르면 어떻게 된다)\n"
         "질문: {\"상황\": {\"경계\": \"경계 중\"}, \"선택\": [\"APPROACH\", \"HIDE\"]}\n"
         "상황에 쓸 수 있는 항목과 값: 사람(걷는 중/서 있음), 경계(경계 중/평온), 손(움직임/쉼), 모기(착지/비행), "
         "피부거리(<1m/1~2m/>2m). 선택은 APPROACH, HIDE, MOVE_TO, EVADE 중 2개 이상.")

ASK_B = ("위는 가설과, 질문에 대해 전체 기록에서 센 결과다. 숫자가 가설을 뒷받침하는지 판단한다. 비교한 선택 사이의 차이가 작거나 "
         "표본 부족이면 폐기한다. 숫자가 가설과 다르면 숫자에 맞게 고친다.\n"
         "형식(두 줄만):\n판정: 유지 / 수정 / 폐기 중 하나\n"
         "교훈: (조건)이면 (무엇을 고르고 무엇을 피한다). 근거: (위 숫자)   ← 폐기면 '교훈: 없음'\n"
         "조건은 위 [기록 확인]의 상황 문구를 그대로 옮겨 쓴다.")

ASK_C = ("위는 가설을 기록으로 확인해서 남긴 교훈들이다. 겹치는 것은 합치고, 서로 맞지 않으면 근거 숫자가 강한 쪽만 남겨 "
         "최대 {n}개로 정리한다. 모든 상황에 똑같이 적용되는 교훈은 쓰지 않는다.\n"
         "조건은 플래너가 받는 지시문에 그대로 적히는 문구로만 쓰고, 교훈 하나에 조건은 최대 2개다. 쓸 수 있는 문구: "
         + ", ".join(PHRASES) + ".\n"
         "형식(교훈마다 한 줄): - (조건)이면 (무엇을 고르고 무엇을 피한다). (근거 숫자)")


def parse_query(text: str, pair_choices: List[str]) -> Tuple[Optional[Tuple[Dict[str, str], List[str]]], str]:
    """The model's question. With one choice only, the pair's other choice is added (the situation stays the model's)."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None, "no json"
    try:
        q = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None, "bad json"
    sit = {k: v for k, v in (q.get("상황") or {}).items() if k in KEYS and v in KEYS[k]}
    if len(sit) > MAX_COND:
        sit = dict(list(sit.items())[:MAX_COND])
    ch = list(dict.fromkeys(c for c in (q.get("선택") or []) if c in SUBGOALS))
    note = "own"
    if len(ch) < 2:
        ch = list(dict.fromkeys(ch + pair_choices))
        note = "own situation, pair choices added"
    return ((sit, ch), note) if len(ch) >= 2 else (None, "no choices")


def moment(tag: str, r: dict) -> str:
    return (f"[{tag}] {r['episode']} {r['t']:.1f}초\n{r['view']}\n"
            f"선택: {r['choice']} {r['target']}\n직후 5초: {r['after']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--pairs", type=int, default=12)
    ap.add_argument("--max-lessons", type=int, default=4)
    ap.add_argument("--mock", action="store_true", help="no model; fixed answers (pipeline check)")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rec = Record(Path(args.run))
    print(f"{len(rec.episodes)} episodes, {len(rec.rows)} decisions", flush=True)

    if args.mock:
        def write(system, user, n):  # noqa: ARG001
            if user.endswith(ASK_A):
                return '가설: 경계 중 접근은 위험하다\n질문: {"상황": {"경계": "경계 중"}, "선택": ["APPROACH", "HIDE"]}'
            if user.endswith(ASK_B):
                return "판정: 유지\n교훈: 경계 중일 때 HIDE를 고르고 APPROACH를 피한다. 근거: 위 숫자"
            return "- 경계 중일 때 HIDE를 고르고 APPROACH를 피한다. (근거)"
    else:
        import lessons as L
        write = L.Writer(args.model)

    log = open(out / "steps.jsonl", "w", encoding="utf-8")
    t_all = time.time()
    kept = []
    n_fallback = 0
    for i, (a, b) in enumerate(pick_pairs(rec, args.pairs)):
        prompt_a = moment("A", a) + "\n\n" + moment("B", b) + "\n\n" + ASK_A
        ans_a = write(SYSTEM, prompt_a, 160)
        hyp = (re.search(r"가설:\s*(.*)", ans_a) or [None, ans_a.splitlines()[0] if ans_a else ""])[1]
        q, q_note = parse_query(ans_a, sorted({a["choice"], b["choice"]}))
        fallback = q is None
        n_fallback += fallback
        if fallback:  # the model's question could not be read: ask about this pair's own situation and choices
            q = (dict(a["sit"]), sorted({a["choice"], b["choice"]}))
        text, raw = rec.query(*q)
        prompt_b = f"가설: {hyp}\n\n[기록 확인]\n{text}\n\n" + ASK_B
        ans_b = write(SYSTEM, prompt_b, 160)
        verdict = (re.search(r"판정:\s*(\S+)", ans_b) or [None, "?"])[1]
        lesson = (re.search(r"교훈:\s*(.*)", ans_b) or [None, ""])[1].strip()
        rec_ = {"pair": i + 1, "a": a["episode"] + f"@{a['t']:.1f}", "b": b["episode"] + f"@{b['t']:.1f}",
                "prompt_a": prompt_a, "answer_a": ans_a, "hypothesis": hyp, "query": {"상황": q[0], "선택": q[1]},
                "query_fallback": fallback, "query_note": q_note, "counts": raw, "prompt_b": prompt_b, "answer_b": ans_b,
                "verdict": verdict, "lesson": lesson}
        log.write(json.dumps(rec_, ensure_ascii=False) + "\n")
        log.flush()
        if verdict.startswith(("유지", "수정")) and lesson and lesson != "없음":
            kept.append((lesson, text))
        print(f"pair {i + 1}: {verdict} | {hyp[:60]}", flush=True)
    log.close()

    body = "\n\n".join(f"{j + 1}. {l}\n[확인한 숫자]\n{t}" for j, (l, t) in enumerate(kept))
    prompt_c = f"[남은 교훈 {len(kept)}개]\n{body}\n\n" + ASK_C.format(n=args.max_lessons)
    (out / "final_prompt.txt").write_text(SYSTEM + "\n\n" + prompt_c + "\n", encoding="utf-8")
    final = write(SYSTEM, prompt_c, 400) if kept else ""
    lines, dropped = [], []
    for l in (l.strip() for l in final.splitlines() if l.strip().startswith(("-", "*"))):
        head = re.split(r"이면|일 때", l, maxsplit=1)[0]
        k = cond_count(head)
        (lines if 1 <= k <= MAX_COND else dropped).append(l)
    lines = lines[: args.max_lessons]
    (out / "dropped.txt").write_text("\n".join(dropped) + "\n", encoding="utf-8")
    (out / "lessons.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    summary = (f"쌍 {args.pairs}개, 남긴 교훈 {len(kept)}개, 최종 {len(lines)}개 (조건 문구 검사로 뺀 것 {len(dropped)}개), "
               f"질문 해석 실패 {n_fallback}개, 소요 {time.time() - t_all:.0f}초")
    (out / "summary.txt").write_text(summary + "\n\n" + final + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines) + "\n\n" + summary, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

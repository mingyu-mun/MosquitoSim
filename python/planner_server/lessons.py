"""Let the planner model write lessons from its own evaluation results (11/29).

Input (observable only, "A + B"):
  A  episode results: success / caught / timeout, time, room type, landings, alert and hiding time
  B  the planner's own decisions: what it saw (the instruction text), what it chose, and what happened next
Never used: hidden / clear_path / reachable flags, hand distances per skin, the improved rule's or any other
planner's command (privileged or not the model's own).

Stages, each saved so the way the lessons were formed can be read afterwards:
  1. traces/<episode>.txt     one episode as the model reads it (decision by decision)
  2. reflections.jsonl        per episode: the model's cause + lesson (prompt and answer)
  3. stats.json               aggregate results computed by this script (no model)
  4. lessons_prompt.txt       what the model got for the final lessons
     lessons.md              the final lessons (the model's answer, unedited)
     check.txt               automatic checks: cited episodes exist, every lesson has a condition, coverage

  python planner_server/lessons.py --run results/compare/<time>/eval/vlm__val__p1s1__fixed0 \
      --model models/Qwen3-VL-4B-Instruct --out results/lessons/<time>/vlm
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

EVENT_KO = {"episode_start": "시작", "alert_start": "경계 시작", "alert_end": "경계 끝", "hand_active": "손이 움직임",
            "subgoal_timeout": "지시 시간 초과(8초 안에 못 감)", "subgoal_achieved": "지시 달성", "hide_stale": "숨은 곳에서 경계 지속"}
SUBGOAL_KO = {"APPROACH": "접근", "HIDE": "숨기", "MOVE_TO": "이동", "EVADE": "회피"}

REFLECT_SYSTEM = (
    "너는 모기 시뮬레이터 상위 플래너의 경험을 정리하는 분석가다. 플래너는 사람에게 잡히지 않고 피부에 착지해 "
    "3초 동안 흡혈하는 것이 목표이며, 접근(APPROACH)·숨기(HIDE)·이동(MOVE_TO)·회피(EVADE) 중 하나를 고른다. "
    "아래는 한 에피소드에서 플래너가 본 상황과 고른 지시, 그 직후에 일어난 일이다. 기록에 있는 사실만 근거로 쓴다.")
REFLECT_ASK = (
    "이 에피소드의 결과에 가장 큰 영향을 준 결정 하나를 짚고, 다음에 같은 상황에서 바꾸거나 유지할 점을 쓴다.\n"
    "형식(두 줄만):\n원인: (몇 초의 어떤 결정이 어떤 결과로 이어졌는지)\n교훈: (어떤 상황일 때) (무엇을) 하라/하지 마라")
FINAL_SYSTEM = (
    "너는 모기 시뮬레이터 상위 플래너가 다음 실험에서 참고할 교훈 목록을 만든다. 근거는 아래의 집계와 에피소드별 "
    "반성뿐이다. 모든 상황에 똑같이 적용되는 교훈(예: 항상 숨어라)은 쓰지 않는다. 교훈마다 적용할 상황을 분명히 한다.")


def load(run: Path):
    episodes = {r["episode"]: r for r in csv.DictReader(open(run / "episodes.csv", encoding="utf-8"))}
    decisions = collections.defaultdict(list)
    for line in open(run / "decisions.jsonl", encoding="utf-8"):
        if line.strip():
            d = json.loads(line)
            if d["episode"] in episodes:
                decisions[d["episode"]].append(d)
    for v in decisions.values():
        v.sort(key=lambda d: d["decision"])
    return episodes, decisions


def f(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def outcome(e) -> str:
    t = f(e["sim_time"])
    if e["success"] == "True":
        return f"흡혈 성공 ({t:.1f}초)"
    if e["caught"] == "True":
        return f"잡힘 ({t:.1f}초)"
    if e["trapped"] == "True":
        return f"트랩에 걸림 ({t:.1f}초)"
    return f"시간 초과 ({t:.0f}초)"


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
    failed = re.findall(r"(S\d) [^,\n]*?\(착지 실패\)", instr)
    if failed:
        parts.append("착지 실패 피부 " + ",".join(failed))
    return ", ".join(parts)


def target_of(d) -> str:
    """The command with its target's numbers and its room-independent attributes (situations.target_attrs)."""
    from situations import target_attrs, view_of
    cmd = d.get("command") or {}
    sg, tg = cmd.get("subgoal"), cmd.get("target")
    if not sg:
        return "응답 없음/형식 오류"
    attrs = target_attrs(cmd, view_of(d.get("instruction") or ""))
    return _numbers_of(d, sg, tg) + (f" [{', '.join(attrs)}]" if attrs else "")


def _numbers_of(d, sg, tg) -> str:
    label = f"{sg}"
    if tg and tg.startswith("S"):
        m = re.search(rf"{tg} ([^,\n]*?) ([\d.]+)m", d["instruction"])
        label += f" {tg}" + (f"({m.group(1)}, {m.group(2)}m)" if m else "")
    elif tg and tg.startswith("P"):
        m = re.search(rf"{tg} ([\d.]+)m / ([\d.]+)m / ([\d.]+)m", d["instruction"])
        label += f" {tg}" + (f"(모기에서 {m.group(1)}m, 머리에서 {m.group(2)}m, 높이 {m.group(3)}m)" if m else "")
    return label


def trace(ep_id: str, e, ds) -> str:
    lines = [f"에피소드 {ep_id} | 방 {e.get('room_type', '')} {e.get('layout', '')} | 시작 거리 {f(e.get('start_dist')):.1f}m",
             f"결과: {outcome(e)} | 착지 {e.get('landings')}회, 흡혈 도중 이륙 {e.get('feed_breaks')}회, "
             f"경계 {f(e.get('alert_time')):.0f}초, 숨기 지시 중 {f(e.get('hide_time')):.0f}초"]
    end = f(e["sim_time"])

    def at(d):  # episode-relative time (requested_at is the eval loop's global clock)
        return f(d.get("sim_time"), f(d.get("requested_at")))

    for i, d in enumerate(ds):
        t = at(d)
        ev = ", ".join(EVENT_KO.get(x, x) for x in d.get("events") or []) or "-"
        nxt = ds[i + 1] if i + 1 < len(ds) else None
        if nxt is not None:
            after = (f"{at(nxt) - t:.1f}초 뒤 "
                     + (", ".join(EVENT_KO.get(x, x) for x in nxt.get("events") or []) or "다음 결정"))
        else:
            after = f"{max(0.0, end - t):.1f}초 뒤 에피소드 끝: {outcome(e)}"
        lines.append(f"- {t:.1f}초 [{ev}] {state_of(d['instruction'])} → {target_of(d)} → {after}")
    return "\n".join(lines)


def stats(episodes, decisions) -> dict:
    n = len(episodes)
    res = collections.Counter("success" if e["success"] == "True" else "caught" if e["caught"] == "True"
                              else "timeout" for e in episodes.values())
    by_first = collections.defaultdict(collections.Counter)
    by_alert = collections.defaultdict(collections.Counter)
    early = 0
    for ep, e in episodes.items():
        o = "success" if e["success"] == "True" else "caught" if e["caught"] == "True" else "timeout"
        ds = decisions.get(ep, [])
        if ds:
            by_first[(ds[0].get("command") or {}).get("subgoal", "INVALID")][o] += 1
        for d in ds:
            if "alert_start" in (d.get("events") or []):
                by_alert[(d.get("command") or {}).get("subgoal", "INVALID")][o] += 1
        if e["caught"] == "True" and f(e["sim_time"]) < 3.5:
            early += 1
    return {"episodes": n, "results": dict(res), "caught_within_3_5s": early,
            "first_decision_vs_result": {k: dict(v) for k, v in by_first.items()},
            "decision_at_alert_start_vs_episode_result": {k: dict(v) for k, v in by_alert.items()}}


def stats_text(s: dict) -> str:
    r = s["results"]
    lines = [f"에피소드 {s['episodes']}개: 성공 {r.get('success', 0)}, 잡힘 {r.get('caught', 0)} "
             f"(그중 시작 3.5초 안 {s['caught_within_3_5s']}), 시간 초과 {r.get('timeout', 0)}"]
    lines.append("첫 결정별 결과: " + "; ".join(
        f"{SUBGOAL_KO.get(k, k)} {sum(v.values())}번 → 성공 {v.get('success', 0)}, 잡힘 {v.get('caught', 0)}, 시간 초과 {v.get('timeout', 0)}"
        for k, v in s["first_decision_vs_result"].items()))
    lines.append("경계 시작 때의 결정별 (그 에피소드의) 결과: " + "; ".join(
        f"{SUBGOAL_KO.get(k, k)} {sum(v.values())}번 → 성공 {v.get('success', 0)}, 잡힘 {v.get('caught', 0)}, 시간 초과 {v.get('timeout', 0)}"
        for k, v in s["decision_at_alert_start_vs_episode_result"].items()))
    return "\n".join(lines)


class Writer:
    def __init__(self, model: str) -> None:
        from backends import TransformersBackend
        self.be = TransformersBackend(model)

    def __call__(self, system: str, user: str, max_new_tokens: int) -> str:
        msgs = [{"role": "system", "content": [{"type": "text", "text": system}]},
                {"role": "user", "content": [{"type": "text", "text": user}]}]
        be = self.be
        inputs = be.processor.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True, return_dict=True,
                                                  return_tensors="pt").to(be.net.device)
        with be.torch.inference_mode():
            out = be.net.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
        return be.processor.batch_decode(out[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0].strip()


def check(lessons: str, episodes) -> str:
    items = [l for l in lessons.splitlines() if re.match(r"\s*(\d+[.)]|[-*])\s+", l)]
    cited = re.findall(r"r\d{2}e\d{4}", lessons)
    known = {ep.split("/")[-1] for ep in episodes}
    bad = sorted(set(c for c in cited if c not in known))
    cond = [l for l in items if re.search(r"(때|면|경우|중에|이면|라면|동안)", l)]
    out = [f"교훈 항목 {len(items)}개, 조건이 있는 항목 {len(cond)}개",
           f"인용한 에피소드 {len(set(cited))}개 (없는 에피소드 {len(bad)}: {', '.join(bad) if bad else '-'})"]
    for l in items:
        if l not in cond:
            out.append(f"  조건 없음: {l.strip()}")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="folder with episodes.csv and decisions.jsonl of one condition")
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-lessons", type=int, default=8)
    args = ap.parse_args()
    run, out = Path(args.run), Path(args.out)
    (out / "traces").mkdir(parents=True, exist_ok=True)
    episodes, decisions = load(run)
    print(f"{run.name}: {len(episodes)} episodes, {sum(len(v) for v in decisions.values())} decisions", flush=True)

    s = stats(episodes, decisions)
    (out / "stats.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    write = Writer(args.model)
    t_all = time.time()

    reflections = []
    with open(out / "reflections.jsonl", "w", encoding="utf-8") as rf:
        for i, ep in enumerate(sorted(episodes)):
            short = ep.split("/")[-1]
            tr = trace(short, episodes[ep], decisions.get(ep, []))
            (out / "traces" / f"{short}.txt").write_text(tr + "\n", encoding="utf-8")
            prompt = tr + "\n\n" + REFLECT_ASK
            t0 = time.time()
            ans = write(REFLECT_SYSTEM, prompt, 160)
            rec = {"episode": short, "outcome": outcome(episodes[ep]), "prompt": prompt, "answer": ans,
                   "seconds": round(time.time() - t0, 1)}
            reflections.append(rec)
            rf.write(json.dumps(rec, ensure_ascii=False) + "\n")
            rf.flush()
            print(f"{i + 1}/{len(episodes)} {short} {rec['outcome']} ({rec['seconds']} s)", flush=True)

    body = "\n".join(f"[{r['episode']}] {r['outcome']}\n{r['answer']}" for r in reflections)
    final_prompt = (
        f"[집계]\n{stats_text(s)}\n\n[에피소드별 반성]\n{body}\n\n"
        f"위 근거로 다음 실험에서 쓸 교훈을 최대 {args.max_lessons}개 쓴다. 형식(교훈마다):\n"
        "1. 상황: (언제 — 사람 상태, 손, 모기 상태, 경과 시간 등)\n"
        "   행동: (무엇을 하고 무엇을 하지 않는다)\n"
        "   근거: (해당 에피소드 ID 2개 이상과, 그렇게 했을 때와 안 했을 때의 결과)\n"
        "서로 겹치는 교훈은 합치고, 근거가 한두 에피소드뿐인 교훈은 '(근거 약함)'을 붙인다.")
    (out / "lessons_prompt.txt").write_text(FINAL_SYSTEM + "\n\n" + final_prompt + "\n", encoding="utf-8")
    t0 = time.time()
    lessons = write(FINAL_SYSTEM, final_prompt, 1200)
    (out / "lessons.md").write_text(lessons + "\n", encoding="utf-8")
    chk = check(lessons, episodes)
    (out / "check.txt").write_text(chk + f"\n\n소요: 반성 {t0 - t_all:.0f}초, 최종 {time.time() - t0:.0f}초\n",
                                   encoding="utf-8")
    print("\n" + lessons + "\n\n" + chk, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

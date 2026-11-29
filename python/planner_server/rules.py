"""The planner writes and rewrites its own rules from measured results (11/29), after OPRO-style optimisation
by prompting: the model sees every earlier rule list with its score and the situation-level counts of its own
runs, and writes a new list of at most 5 rules. The new list is measured (48 episodes, same rooms and starts),
its score is added to the history, and the next round starts from there.

Only the model writes rules. This script measures (scores, paired changes, situation tables from the planner's
own instruction text, commands and the events that followed), checks the format (no skin / spot numbers, no
distances or times, one subgoal named) and keeps the history. Privileged fields (hidden, reachable, another
planner's command) are never read.

  rules.py record --history H --run <compare>/eval/vlm__val__p1s1__fixed0 [--rules rules.txt|playbook.json] --note ...
  rules.py write  --history H --model models/Qwen3-VL-4B-Instruct --out results/rules/<time>
     -> rules.txt (what the planner gets), prompt.txt, answer.json (raw answers, checks)
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import situations as S  # noqa: E402
from runs import f, load, result  # noqa: E402

MAX_RULES = 5
MAX_LEN = 150
_IDS = re.compile(r"(?<![A-Za-z])[SP]\d+")
_NUMBERS = re.compile(r"\d+(?:\.\d+)?\s*(?:m|cm|초|%|회|번)")
_RULE = re.compile(r"^\s*상황\s*:\s*(.+?)\s*(?:→|->)\s*행동\s*:\s*(.+)$", re.S)
_SUBGOAL = re.compile(r"APPROACH|HIDE|MOVE_TO|EVADE")
_JSON = re.compile(r"\{.*\}", re.S)


# ---------------------------------------------------------------------------------------------- history
def score(run: Path) -> dict:
    episodes, _ = load(run)
    c = collections.Counter(result(e) for e in episodes.values())
    ok = [f(e["sim_time"]) for e in episodes.values() if result(e) == "success"]
    return {"n": len(episodes), "success": c["success"], "caught": c["caught"], "timeout": c["timeout"],
            "trapped": c["trapped"], "success_median_s": round(statistics.median(ok), 1) if ok else None}


def rank(a: dict) -> Tuple[int, int]:
    """Better attempts first: more successes, then fewer catches."""
    return (a["score"]["success"], -a["score"]["caught"])


def read_rules(path: Optional[str]) -> List[str]:
    if not path:
        return []
    p = Path(path)
    if p.suffix == ".json":   # an older playbook: its bullets' contents
        return [b["content"] for b in json.loads(p.read_text(encoding="utf-8")).get("bullets", [])]
    return [re.sub(r"^\s*[-*\d.)]+\s*", "", l).strip() for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def load_history(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"attempts": []}


def paired(run_a: Path, run_b: Path) -> Optional[dict]:
    """Same episodes (same start) in two runs: how results moved from a to b."""
    ea, _ = load(run_a)
    eb, _ = load(run_b)
    keys = [k for k in ea if k in eb and ea[k].get("start_key") == eb[k].get("start_key")]
    if not keys:
        return None
    moves = collections.Counter((result(ea[k]), result(eb[k])) for k in keys)
    return {"episodes": len(keys), "moves": {f"{a}->{b}": n for (a, b), n in moves.items() if a != b},
            "gained": sum(n for (a, b), n in moves.items() if a != "success" and b == "success"),
            "lost": sum(n for (a, b), n in moves.items() if a == "success" and b != "success")}


# ---------------------------------------------------------------------------------------------- format
def problem(rule: str) -> Optional[str]:
    """Why a rule breaks the format, or None."""
    if len(rule) > MAX_LEN:
        return f"{MAX_LEN}자 초과"
    if not _RULE.match(rule):
        return "'상황: … → 행동: …' 형식 아님"
    if _IDS.search(rule):
        return "피부·후보 번호(S1, P3 등) 포함"
    if _NUMBERS.search(rule):
        return "거리·시각·횟수 숫자 포함"
    if not _SUBGOAL.search(_RULE.match(rule).group(2)):
        return "행동에 APPROACH·HIDE·MOVE_TO·EVADE 중 하나가 없음"
    return None


def parse(text: str) -> Optional[dict]:
    m = _JSON.search(text or "")
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) and isinstance(obj.get("rules"), list) else None


# ---------------------------------------------------------------------------------------------- prompt
KO = {"success": "성공", "caught": "잡힘", "timeout": "90초 시간 초과", "trapped": "트랩"}
SYSTEM = (
    "너는 모기 시뮬레이터의 상위 플래너가 따를 규칙 목록을 고쳐 쓰는 역할이다. 플래너는 너와 같은 모델이고, 규칙은 "
    "플래너의 시스템 프롬프트 끝에 붙는다. 플래너는 규칙을 글자 그대로 따른다. 목표는 같은 48개 에피소드에서 흡혈 "
    "성공을 늘리는 것이다(잡힘과 90초 시간 초과는 모두 실패). 지난 시도들의 규칙과 점수, 실행 기록의 상황별 집계만 "
    "근거로 판단한다.")
PLANNER = (
    "[플래너가 보는 것] 매 결정마다 사람 상태(서 있음/걷는 중, 평온/경계 중), 손(쉬는 중/움직이는 중, 거리, 다가오는 속도), "
    "모기(비행 중/착지 중과 흡혈 진행), 피부 5곳의 거리(착지 실패 표시), 후보 지점들의 거리·높이(지금 숨은 곳 표시), 직전 "
    "지시, 방 이미지. 결정은 사건이 생길 때마다 한다: 에피소드 시작, 경계 시작/끝, 손이 움직임, 지시 달성, 지시 시간 "
    "초과(8초 안에 못 감).\n"
    "[고를 수 있는 지시] APPROACH(피부): 그 피부에 착지해 3초 흡혈. HIDE(후보 지점): 숨어서 멈춤. MOVE_TO(후보 지점): "
    "이동. EVADE: 다가오는 손에서 멀어짐.\n"
    "[사람] 모기 소리를 들으면 경계하며 둘러보고, 모기를 보면 손으로 친다. 경계는 몇 초 뒤 풀리지만 모기가 계속 보이면 "
    "이어질 수 있다.")
IMAGE_NOTE = ("[예시 이미지] 아래는 위 상황들에서 같은 행동이 좋게 끝난 결정과 나쁘게 끝난 결정이다. 이미지는 그 결정 때 "
              "플래너가 본 방 전경(방 모서리 두 곳)이다. 빨간 M은 모기, 하늘색 S는 피부, 노란 P는 후보 지점이다. 사람이 "
              "어느 쪽을 보는지, 모기나 후보 지점이 가구에 가려지는지 두 예를 비교한다. 번호는 방마다 다르므로 규칙에는 "
              "번호 대신 보이는 차이(사람 시야 밖, 가구 뒤 등)를 쓴다.")
AFTER_NOTE = ("[표 읽는 법] '직후 사건'은 그 결정 다음에 일어난 일이다. 손 움직임·잡힘은 위험, 경계 끝까지 무사·흡혈 "
              "성공은 좋음, 경계 시작은 사람이 모기를 알아챔, 지시 달성은 지시대로 도착함, 지시 시간 초과는 8초 안에 "
              "못 가서 시간을 잃음. '10초 안에 잡힘'은 그 결정 뒤 10초 안에 잡힌 수다.")
ASK = """[쓰는 법]
- 규칙은 최대 {max_rules}개. 한 줄에 하나, 형식: '상황: (언제) → 행동: (APPROACH·HIDE·MOVE_TO·EVADE 중 하나와 대상)'.
- 상황에 쓸 말: {situation_words}.
- 대상에 쓸 말: {target_words}.
- 피부·후보 번호(S1, P3)와 거리·시각·횟수 숫자는 쓰지 않는다(방마다 다르다).
- 예시 이미지에서 좋게 끝난 예와 나쁘게 끝난 예의 차이가 보이면, 그 차이를 규칙의 조건이나 대상으로 쓴다.
- 점수가 나빠진 시도의 규칙은 지우거나 고친다. 좋았던 시도의 규칙은 지킨다. 표에서 반복되며 시간을 잃는 행동이 보이면, 그만두고 다른 행동으로 바꾸는 조건을 규칙에 넣는다.
- 지난 시도와 똑같은 규칙 목록은 쓰지 않는다.
JSON 하나만 출력한다:
{{"analysis": "점수와 표에서 본 것, 무엇을 왜 바꾸는지 3문장 이내", "rules": ["상황: ... → 행동: ...", ...]}}"""


NOTES = {"none": "규칙 없음", "old-playbook": "이전 방식: 에피소드별 교훈으로 만든 플레이북"}


def attempt_text(a: dict) -> str:
    s = a["score"]
    note = NOTES.get(a.get("note", ""), "")
    head = (f"시도 {a['id']}" + (f" ({note})" if note else "") + f": 성공 {s['success']}/{s['n']}, 잡힘 {s['caught']}, "
            f"90초 시간 초과 {s['timeout']}" + (f", 트랩 {s['trapped']}" if s.get("trapped") else "")
            + (f" (시간 제한으로 {s['n']}개만 끝남)" if s["n"] < 48 else ""))
    body = "\n".join(f"  - {r}" for r in a["rules"]) or "  (규칙 없음)"
    return head + "\n" + body


def change_table(base: Dict[str, list], new: Dict[str, list], top: int = 8) -> str:
    """How the planner's choices per situation moved from one run to the other."""
    keys = sorted(set(base) | set(new), key=lambda k: -(len(base.get(k, [])) + len(new.get(k, []))))[:top]
    lines = ["상황 | 이전 행동 (위험한 직후 사건) | 이번 행동 (위험한 직후 사건)"]

    def cell(rows):
        if not rows:
            return "-"
        c = collections.Counter(r.subgoal for r in rows)
        bad = sum(1 for r in rows if r.after in ("손 움직임", "에피소드 끝: 잡힘") or r.caught_10s)
        lost = sum(1 for r in rows if r.after == "지시 시간 초과")
        return (", ".join(f"{a} {n}" for a, n in c.most_common()) + f" (위험 {bad}"
                + (f", 지시 시간 초과 {lost}" if lost else "") + ")")
    for k in keys:
        lines.append(f"{k} | {cell(base.get(k, []))} | {cell(new.get(k, []))}")
    return "\n".join(lines)


def pick_images(paths: List[str], n: int = 2) -> List[str]:
    """Two room overviews from opposite corners (overview0, overview2), else the first overviews."""
    ov = [p for p in paths if "overview" in Path(p).name]
    pref = [p for p in ov if Path(p).stem.endswith(("overview0", "overview2"))]
    return (pref + [p for p in ov if p not in pref])[:n]


def as_text(parts) -> str:
    return "".join(p if isinstance(p, str) else f"\n<이미지: {p['image']}>\n" for p in parts)


def build_prompt(hist: dict, max_rules: int = MAX_RULES, top_situations: int = 3, images: bool = True,
                 n_images: int = 2, exists=None) -> Tuple[list, dict]:
    """Every attempt with its score; how the latest run changed against a reference run (the best attempt, or
    the one before when the latest is the best); the latest run's situation tables; per situation, the planner's
    images of one decision that ended well and one that ended badly. Returns text and image parts."""
    exists = exists or (lambda p: Path(p).exists())
    atts = hist["attempts"]
    best = max(atts, key=rank)
    latest = atts[-1]
    ref = best if best is not latest else (atts[-2] if len(atts) > 1 else None)
    parts = [PLANNER, "", "[지난 시도: 점수 낮은 순]"]
    parts += [attempt_text(a) for a in sorted(atts, key=rank)]
    parts += ["", f"가장 좋은 시도: {best['id']}. 가장 최근 시도: {latest['id']}."]
    meta = {"best": best["id"], "latest": latest["id"], "reference": ref["id"] if ref else None, "images": []}
    el, dl = load(Path(latest["run"]))
    gl = S.collect(el, dl)
    if ref is not None:
        pr = paired(Path(ref["run"]), Path(latest["run"]))
        if pr:
            mv = ", ".join(f"{KO[k.split('->')[0]]}→{KO[k.split('->')[1]]} {n}" for k, n in
                           sorted(pr["moves"].items(), key=lambda kv: -kv[1]))
            parts += [f"[같은 시작끼리 {ref['id']} → {latest['id']}] 성공을 얻음 {pr['gained']}, 잃음 {pr['lost']}. "
                      f"결과가 바뀐 에피소드: {mv or '없음'}"]
            meta["paired"] = pr
        er, dr = load(Path(ref["run"]))
        parts += ["", f"[상황별 행동 변화: {ref['id']} → {latest['id']}]", change_table(S.collect(er, dr), gl, top=6)]
    parts += ["", AFTER_NOTE, "", f"[가장 최근 시도 {latest['id']}의 상황별 집계]"]
    top = sorted(gl.items(), key=lambda kv: -len(kv[1]))[:top_situations]
    for k, rows in top:
        parts += [S.table(k, rows, samples=1, min_attr=8), ""]
    text = ["\n".join(parts)]
    if images:
        shown = []
        for k, rows in top:
            pair = S.contrast(rows, have_image=lambda d: len([p for p in pick_images(d.images, n_images)
                                                              if exists(p)]) == n_images)
            if not pair:
                continue
            for tag, d in (("좋게 끝남", pair[0]), ("나쁘게 끝남", pair[1])):
                imgs = pick_images(d.images, n_images)
                shown.append({"situation": k, "episode": d.episode, "sim_time": d.sim_time, "tag": tag,
                              "action": d.action, "after": d.after, "images": imgs})
                text.append(f"\n[{k}] {tag}: {d.episode} {d.sim_time:.1f}초, {d.state} → {d.action} → "
                            f"{d.after_s:.1f}초 뒤 {d.after}\n")
                text += [{"type": "image", "image": p} for p in imgs]
        if shown:
            text.insert(1, "\n\n" + IMAGE_NOTE + "\n")
        meta["images"] = shown
    text.append("\n\n" + ASK.format(max_rules=max_rules, situation_words=S.SITUATION_WORDS,
                                      target_words=S.TARGET_WORDS))
    return text, meta


def check(obj: Optional[dict], hist: dict, max_rules: int) -> Tuple[List[str], List[str]]:
    """(usable rules, problems)."""
    if obj is None:
        return [], ["JSON이 아님(또는 rules 목록이 없음)"]
    good, bad = [], []
    for r in obj["rules"][:max_rules]:
        r = str(r).strip()
        p = problem(r)
        (bad if p else good).append(f"{r}  <- {p}" if p else r)
    if len(obj["rules"]) > max_rules:
        bad.append(f"규칙이 {len(obj['rules'])}개라 앞의 {max_rules}개만 봄")
    if not good:
        bad.append("쓸 수 있는 규칙이 없음")
    elif any(set(good) == set(a["rules"]) for a in hist["attempts"]):
        bad.append("지난 시도와 똑같은 규칙 목록")
    return good, bad


# ---------------------------------------------------------------------------------------------- commands
def cmd_record(args) -> int:
    hp = Path(args.history)
    hist = load_history(hp)
    run = Path(args.run)
    a = {"id": f"a{len(hist['attempts'])}", "note": args.note or "", "rules": read_rules(args.rules),
         "run": str(run.resolve()), "score": score(run), "recorded": time.strftime("%Y-%m-%d %H:%M")}
    if hist["attempts"]:
        best = max(hist["attempts"], key=rank)
        a["vs_best"] = {"id": best["id"], **(paired(Path(best["run"]), run) or {})}
    hist["attempts"].append(a)
    hp.parent.mkdir(parents=True, exist_ok=True)
    hp.write_text(json.dumps(hist, ensure_ascii=False, indent=2), encoding="utf-8")
    s = a["score"]
    print(f"{a['id']} 기록: 성공 {s['success']}/{s['n']}, 잡힘 {s['caught']}, 90초 시간 초과 {s['timeout']}"
          + (f" | {a['vs_best']['id']} 대비 같은 시작: 얻음 {a['vs_best'].get('gained')}, 잃음 {a['vs_best'].get('lost')}"
             if "vs_best" in a else ""))
    return 0


def cmd_write(args) -> int:
    import runs
    hist = load_history(Path(args.history))
    if not hist["attempts"]:
        print("history is empty: record at least one run first")
        return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    print(f"writing attempt a{len(hist['attempts'])} (history: "
          + ", ".join(f"{x['id']} {x['score']['success']}/{x['score']['n']}" for x in hist["attempts"]) + ")", flush=True)
    prompt, meta = build_prompt(hist, args.max_rules, images=not args.no_images)
    (out / "prompt.txt").write_text(SYSTEM + "\n\n" + as_text(prompt) + "\n", encoding="utf-8")
    print(f"prompt: {len(as_text(prompt))} chars, {len(meta['images'])} example decisions with images", flush=True)
    write = runs.Writer(args.model)
    tries = []
    user = prompt
    rules: List[str] = []
    for i in range(args.tries):
        t0 = time.time()
        raw = write(SYSTEM, user, args.max_new_tokens)
        obj = parse(raw)
        rules, bad = check(obj, hist, args.max_rules)
        tries.append({"raw": raw, "json": obj, "usable": rules, "problems": bad, "seconds": round(time.time() - t0, 1)})
        print(f"try {i + 1}: {len(rules)} rules, problems: {bad or '-'} ({time.time() - t0:.0f} s)", flush=True)
        if not bad:
            break
        user = prompt + ["\n\n[직전 답의 문제] " + "; ".join(bad) + "\n위 문제를 고쳐 JSON 하나만 다시 출력한다."]
    (out / "answer.json").write_text(json.dumps({**meta, "tries": tries}, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
    if not rules:
        print("no usable rules; rules.txt not written")
        return 2
    (out / "rules.txt").write_text("\n".join(f"- {r}" for r in rules) + "\n", encoding="utf-8")
    last = tries[-1]["json"] or {}
    print(f"\n[analysis] {last.get('analysis', '')}\n\n" + "\n".join(f"- {r}" for r in rules), flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record", help="add a measured run to the history")
    r.add_argument("--history", required=True)
    r.add_argument("--run", required=True, help="<compare>/eval/vlm__val__p1s1__fixed0")
    r.add_argument("--rules", default=None, help="rules.txt (or an older playbook.json) the run used; omit for none")
    r.add_argument("--note", default="")
    w = sub.add_parser("write", help="let the model write the next rule list")
    w.add_argument("--history", required=True)
    w.add_argument("--model", required=True)
    w.add_argument("--out", required=True)
    w.add_argument("--max-rules", type=int, default=MAX_RULES)
    w.add_argument("--max-new-tokens", type=int, default=700)
    w.add_argument("--tries", type=int, default=3)
    w.add_argument("--no-images", action="store_true", help="text only (no example images)")
    args = ap.parse_args()
    return cmd_record(args) if args.cmd == "record" else cmd_write(args)


if __name__ == "__main__":
    raise SystemExit(main())

"""Playbook memory for the planner, after PREPING / ACE (11/29).

One round = one evaluation run of the planner (with or without a playbook) turned into an updated playbook:

  gate       skip episodes the planner could not have changed (the low-level policy failed on its own)
  Reflector  one episode (trace + result + the playbook the planner used) -> JSON diagnosis
             {reasoning, error_identification, root_cause_analysis, correct_approach, key_insight, bullet_tags}
  Curator    playbook at the start of the round + that diagnosis -> {reasoning, operations: [{type: ADD, ...}]}
             (only new, non-redundant items; the script adds IDs and counters)
  Conflicts  strategies are '상황: ... → 행동: ...'. Proposals are collected for the whole round first, then grouped
             by situation (similar wording) and by the main subgoal of the action. A situation gets a bullet only
             when one action has at least --agree (default 0.6) of the episodes proposing anything for it; other
             actions are kept as evidence, not as bullets. Evidence accumulates across rounds (playbook.json
             "evidence"). The Validator still decides removals; when it removes a strategy, that action is
             excluded and the situation is decided again from the evidence.
  Validator  after a run that used the playbook: helpful / harmful counts from the Reflector's bullet_tags;
             a bullet with harmful > helpful is removed (rule can change later: --prune)

Sections: strategies (situation -> action), pitfalls (what went wrong and what to avoid), env_facts (observed
facts about the human, hand, alert, low-level flight). Input is observable only (episode results + the
planner's own decisions); never the hidden / reachable flags or another planner's command.

Every step is saved under --out: gate.txt, reflections.jsonl, curations.jsonl, validator.txt, playbook.json,
conflicts.txt, playbook.md (what the planner will read) and playbook_full.md (with counters).

  python planner_server/playbook.py --run <...>/eval/vlm__val__p1s1__fixed0 --model models/Qwen3-VL-4B-Instruct \
      --out results/playbook/<time> [--playbook <previous playbook.json>] [--used <playbook.json the run used>]
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

SECTIONS = {"strategies": ("str", "전략 (상황 → 행동)"), "pitfalls": ("pit", "함정 (피해야 할 것)"),
            "env_facts": ("env", "환경 사실 (관찰된 것)")}
MAX_CONTENT = 160


@dataclass
class Bullet:
    id: str
    section: str
    content: str
    helpful: int = 0
    harmful: int = 0
    source: str = ""       # episode the insight came from
    round: int = 1
    situation: str = ""    # strategies only: situation key and main subgoal of the action
    action: str = ""


@dataclass
class Playbook:
    bullets: List[Bullet] = field(default_factory=list)
    round: int = 1
    next_id: Dict[str, int] = field(default_factory=dict)
    # situation -> {action -> {"content": first wording, "episodes": [...], "pruned": bool}}
    evidence: Dict[str, Dict[str, dict]] = field(default_factory=dict)

    @staticmethod
    def load(path: Optional[Path]) -> "Playbook":
        if not path or not Path(path).exists():
            return Playbook()
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return Playbook([Bullet(**b) for b in d["bullets"]], d.get("round", 1), d.get("next_id", {}),
                        d.get("evidence", {}))

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({"round": self.round, "next_id": self.next_id,
                                    "bullets": [asdict(b) for b in self.bullets], "evidence": self.evidence},
                                   ensure_ascii=False, indent=2),
                        encoding="utf-8")

    def count(self) -> int:
        return len(self.bullets)

    def get(self, bid: str) -> Optional[Bullet]:
        return next((b for b in self.bullets if b.id == bid), None)

    def add(self, section: str, content: str, source: str, situation: str = "", action: str = "") -> Bullet:
        prefix = SECTIONS[section][0]
        n = self.next_id.get(prefix, 1)
        self.next_id[prefix] = n + 1
        b = Bullet(f"{prefix}-{n:03d}", section, content, source=source, round=self.round,
                   situation=situation, action=action)
        self.bullets.append(b)
        return b

    def strategy_for(self, situation: str) -> Optional[Bullet]:
        return next((b for b in self.bullets if b.situation == situation), None)

    def similar(self, content: str, threshold: float = 0.75) -> Optional[Bullet]:
        for b in self.bullets:
            if difflib.SequenceMatcher(None, b.content, content).ratio() >= threshold:
                return b
        return None

    def render(self, top: int = 0, counters: bool = True) -> str:
        """Text of the playbook. top > 0 keeps the best bullets by helpful - harmful (ties: older first)."""
        keep = self.bullets
        if top > 0 and len(keep) > top:
            ranked = sorted(keep, key=lambda b: (-(b.helpful - b.harmful), self.bullets.index(b)))[:top]
            keep = [b for b in self.bullets if b in ranked]
        lines = []
        for sec, (_, title) in SECTIONS.items():
            items = [b for b in keep if b.section == sec]
            if not items:
                continue
            lines.append(f"## {title}")
            for b in items:
                c = f" helpful={b.helpful} harmful={b.harmful}" if counters else ""
                lines.append(f"[{b.id}]{c} :: {b.content}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------------------------- prompts
REFLECTOR_SYSTEM = (
    "너는 모기 시뮬레이터 상위 플래너의 에피소드를 분석하는 Reflector다. 플래너는 사람에게 잡히지 않고 피부에 "
    "착지해 3초 동안 흡혈하는 것이 목표이고, 결정마다 APPROACH(피부)·HIDE(후보 지점)·MOVE_TO(후보 지점)·EVADE 중 "
    "하나를 고른다. 기록에 있는 사실만 근거로 분석한다. 플레이북은 고치지 않는다.")
REFLECTOR_ASK = """위 에피소드를 분석해 JSON 하나만 출력한다(설명 문장 없이). 필드:
{{
  "reasoning": "결과로 이어진 흐름을 2문장 이내로",
  "error_identification": "잘못된 결정(시각과 지시). 성공했다면 결과에 가장 도움이 된 결정",
  "root_cause_analysis": "그 결정이 왜 문제였는지(또는 왜 통했는지)",
  "correct_approach": "같은 상황에서 했어야 할 결정",
  "key_insight": "다음에 쓸 규칙 한 문장: '(어떤 상황)일 때 (무엇을) 하라/하지 마라'",
  "bullet_tags": {tags_hint}
}}"""
CURATOR_SYSTEM = (
    "너는 모기 플래너의 플레이북을 관리하는 Curator다. Reflector의 분석을 보고, 플레이북에 아직 없는 새 내용만 "
    "추가한다. 이미 있는 항목과 뜻이 같으면 추가하지 않는다. 모든 상황에 똑같이 적용되는 규칙(예: 항상 숨어라)은 "
    "추가하지 않는다. 전략의 행동에는 APPROACH·HIDE·MOVE_TO·EVADE 중 하나만 쓴다. 항목 ID와 횟수는 시스템이 "
    "붙이므로 내용에 쓰지 않는다.")
CURATOR_ASK = """[현재 플레이북]
{playbook}

[Reflector 분석: 에피소드 {episode}, 결과 {outcome}]
{reflection}

구역: strategies = '상황: (언제) → 행동: (APPROACH·HIDE·MOVE_TO·EVADE 중 하나와 대상)' 형식의 전략, pitfalls = 피해야 할 실수, env_facts = 관찰된 환경 사실.
숨을 곳 번호(P1 등)와 거리·시각처럼 이번 에피소드에만 맞는 값은 쓰지 않는다. 항목 하나는 {max_len}자 이내. 추가할 것이 없으면 operations를 빈 목록으로 둔다. JSON 하나만 출력한다:
{{"reasoning": "추가하거나 추가하지 않는 이유 한 문장", "operations": [{{"type": "ADD", "section": "strategies|pitfalls|env_facts", "content": "..."}}]}}"""

_JSON_RE = re.compile(r"\{.*\}", re.S)


def parse_json(text: str) -> Optional[dict]:
    m = _JSON_RE.search(text or "")
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


# ---------------------------------------------------------------------------------------------- conflicts
_PREFIX = re.compile(r"^\s*(\[?(str|pit|env)-\d+\]?\s*:?\s*)?(helpful=\d+\s*harmful=\d+\s*::\s*)?")
_RULE = re.compile(r"\s*상황\s*:\s*(.+?)\s*(?:→|->)\s*행동\s*:\s*(.+)", re.S)
_LOOSE = re.compile(r"(.+?(?:\s시|때|중))\s+(.+)", re.S)
# main subgoal of an action: the first one that is not negated ("EVADE 하지 않고", "숨기기 대신", ...)
_KEYWORDS = [("MOVE_TO", "MOVE_TO"), ("APPROACH", "APPROACH"), ("HIDE", "HIDE"), ("EVADE", "EVADE"),
             ("숨", "HIDE"), ("회피", "EVADE"), ("이동", "MOVE_TO"), ("접근", "APPROACH")]
_NEGATION = re.compile(r"^[^,.]{0,8}?(하지\s*않|하지\s*말|않도록|않고|말고|중단|대신|금지|필요\s*없)")
_STOP = ("즉시", "해야 함", "해야함", "해야 한다", "하라", "상황", "때", " 시", "을", "를", "이", "가", "은", "는",
         "의", "에", ".", ",", " ")
SITUATION_MATCH = 0.8


def clean_content(c: str) -> str:
    """Drop an ID or counters the model copied into the content ('str-008: helpful=0 harmful=0 :: ...')."""
    return _PREFIX.sub("", str(c)).strip()


def split_rule(c: str):
    """(situation, action) of a strategy, or None when it is not written as a situation -> action rule."""
    m = _RULE.match(c) or _LOOSE.match(c)
    return (m.group(1).strip(), m.group(2).strip()) if m else None


def action_key(action: str) -> Optional[str]:
    hits = sorted((m.start(), m.end(), v) for k, v in _KEYWORDS for m in re.finditer(re.escape(k), action))
    for _, end, v in hits:
        if not _NEGATION.match(action[end:end + 16]):
            return v
    return None


_SPECIFIC = re.compile(r"\([^)]*\)|[SP]\d+|\d+(?:\.\d+)?\s*(?:m|초)")   # IDs, distances, times of one episode


def _norm(s: str) -> str:
    s = _SPECIFIC.sub("", s)
    for w in _STOP:
        s = s.replace(w, "")
    return s


# situation tags from the planner's own events and states; a rule's situation is keyed by its tags so that
# different wordings of the same moment ('APPROACH S3 지시 시간 초과 시', '피부 접근 후 8초 안에 착지 실패 시') meet
_TAGS = [("에피소드 시작", r"에피소드\s*시작|시작\s*(시|직후|할\s*때|때)|처음"),
         ("평온", r"평온|경계\s*(전|아닐|없)"),
         ("경계 시작", r"경계(가)?\s*시작|경계할\s*때"),
         ("경계 중", r"경계\s*중|경계\s*상태|경계가\s*지속|경계\s*후"),
         ("경계 끝", r"경계(가)?\s*(끝|풀|해제)"),
         ("손 움직임", r"손(이)?\s*(움직임|움직일|움직이)(?!이\s*없|\s*없)"),
         ("손 쉼", r"손(이)?\s*(쉬|움직임이\s*없|움직이지\s*않)"),
         ("지시 시간 초과", r"시간\s*초과|착지\s*실패|못\s*(감|가)|도착\s*(못|실패)"),
         ("지시 달성", r"지시\s*달성|도착\s*후|도착했"),
         ("착지 중", r"착지\s*(후|중|상태)|흡혈\s*(중|이\s*시작|을\s*시작|시작)"),
         ("숨은 곳에서 경계 지속", r"숨은\s*곳|숨어\s*있"),
         # which instruction was running (an APPROACH that timed out is not a HIDE that timed out)
         ("접근 지시", r"APPROACH|접근"),
         ("숨기 지시", r"HIDE|숨기|숨는"),
         ("이동 지시", r"MOVE_TO|이동")]
_TAG_ORDER = [t for t, _ in _TAGS]


def situation_tags(situation: str) -> frozenset:
    return frozenset(t for t, pat in _TAGS if re.search(pat, situation))


def situation_key(situation: str) -> str:
    """'손 움직임 + 경계 중' when the wording names known moments, else the wording itself."""
    tags = situation_tags(situation)
    return " + ".join(t for t in _TAG_ORDER if t in tags) if tags else situation.strip()


def match_situation(situation: str, known) -> Optional[str]:
    """Existing situation key for this wording. Tagged situations meet by tags: the same tags, or one set inside
    the other (a narrower variant counts toward the broader situation, the largest overlap wins). Untagged
    wordings meet by text similarity."""
    tags, key = situation_tags(situation), situation_key(situation)
    if key in known:
        return key
    if tags:
        best, overlap = None, 0
        for k in known:
            kt = frozenset(k.split(" + ")) if all(x in _TAG_ORDER for x in k.split(" + ")) else frozenset()
            if kt and (kt <= tags or tags <= kt) and len(kt & tags) > overlap:
                best, overlap = k, len(kt & tags)
        return best
    best, score, n = None, 0.0, _norm(situation)
    for k in known:
        r = difflib.SequenceMatcher(None, _norm(k), n).ratio()
        if r > score:
            best, score = k, r
    return best if score >= SITUATION_MATCH else None


def decide(actions: Dict[str, dict], agree: float):
    """Winning action of one situation, or None when no action has `agree` of the (not pruned) episodes."""
    live = {a: v for a, v in actions.items() if not v.get("pruned")}
    total = sum(len(v["episodes"]) for v in live.values())
    if not total:
        return None, 0.0
    a, v = max(live.items(), key=lambda kv: len(kv[1]["episodes"]))
    share = len(v["episodes"]) / total
    return (a if share >= agree else None), share


def counts(actions: Dict[str, dict]) -> str:
    return ", ".join(f"{a} {len(v['episodes'])}" + (" (제거됨)" if v.get("pruned") else "")
                     for a, v in sorted(actions.items(), key=lambda kv: -len(kv[1]["episodes"])))


def resolve(pb: "Playbook", situations, agree: float, log: List[str]) -> None:
    """Add a strategy for each situation whose evidence now agrees; report the others."""
    for sit in situations:
        acts = pb.evidence[sit]
        win, share = decide(acts, agree)
        cur = pb.strategy_for(sit)
        head = f"[{sit}] {counts(acts)} -> "
        if cur is not None:
            if win and win != cur.action:
                log.append(head + f"{cur.id}({cur.action}) 유지, 반대 근거 {win}가 {share:.0%}로 우세 (제거는 Validator가 정함)")
            else:
                log.append(head + f"{cur.id}({cur.action}) 유지")
        elif win:
            b = pb.add("strategies", acts[win]["content"], acts[win]["episodes"][0], sit, win)
            log.append(head + f"추가 {b.id}: {win} {share:.0%}")
        elif share == 0.0:
            log.append(head + "보류: 남은 행동 없음 (제거된 행동만 있음)")
        else:
            log.append(head + f"보류: 가장 많은 행동이 {share:.0%} (< {agree:.0%})")


# ---------------------------------------------------------------------------------------------- steps
def gate(e: dict) -> Optional[str]:
    """Reason to skip an episode the planner could not have changed, else None (PREPING's feasibility gate)."""
    if e.get("trapped") == "True":
        return "트랩: 하위 정책의 비행 문제"
    spots, arrived = int(float(e.get("hide_spots") or 0)), int(float(e.get("hide_arrived") or 0))
    if spots >= 3 and arrived == 0:
        return f"숨을 곳 {spots}곳 중 한 곳도 도착 못함: 하위 정책의 비행 문제"
    return None


def ask(write, system: str, user: str, max_new_tokens: int, tries: int = 2):
    raw = ""
    for i in range(tries):
        raw = write(system, user if i == 0 else user + "\n\n반드시 JSON 하나만 출력한다.", max_new_tokens)
        obj = parse_json(raw)
        if obj is not None:
            return obj, raw, i + 1
    return None, raw, tries


def main() -> int:
    from lessons import Writer, load, outcome, trace
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="folder with episodes.csv and decisions.jsonl of one condition")
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--playbook", default=None, help="playbook.json to extend (default: start empty)")
    ap.add_argument("--used", default=None, help="playbook.json the planner used during this run (for bullet_tags)")
    ap.add_argument("--prune", default="harmful>helpful", help="Validator rule; 'none' keeps everything")
    ap.add_argument("--agree", type=float, default=0.6,
                    help="share of a situation's episodes one action needs before it becomes a strategy")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    pb = Playbook.load(Path(args.playbook)) if args.playbook else Playbook()
    if args.playbook:
        pb.round += 1
    used = Playbook.load(Path(args.used)) if args.used else Playbook()
    used_text = used.render(counters=False) if used.count() else ""
    episodes, decisions = load(Path(args.run))
    write = Writer(args.model)
    print(f"{Path(args.run).name}: {len(episodes)} episodes | playbook {pb.count()} bullets (round {pb.round}) | "
          f"used during the run: {used.count()} bullets", flush=True)

    gate_log, tags_total, touched, conflict_log = [], {}, [], []
    start_text = pb.render() or "(비어 있음)"   # every Curator call of the round sees the same playbook
    t_all = time.time()
    with open(out / "reflections.jsonl", "w", encoding="utf-8") as rf, \
            open(out / "curations.jsonl", "w", encoding="utf-8") as cf:
        for i, ep in enumerate(sorted(episodes)):
            e, short = episodes[ep], ep.split("/")[-1]
            why = gate(e)
            if why:
                gate_log.append(f"{short} {outcome(e)}: 제외 ({why})")
                continue
            tr = trace(short, e, decisions.get(ep, []))
            tags_hint = ('{"플레이북 항목 ID": "helpful|harmful|neutral", ...}  '
                         "(이 에피소드의 결정에 영향을 준 항목만; 관계없으면 빈 객체 {})" if used_text else "{}")
            user = ((f"[플래너가 이번 실행에서 쓴 플레이북]\n{used_text}\n\n" if used_text else
                     "[플래너가 이번 실행에서 쓴 플레이북] 없음\n\n")
                    + f"[에피소드 기록]\n{tr}\n\n" + REFLECTOR_ASK.format(tags_hint=tags_hint))
            t0 = time.time()
            refl, raw, tries = ask(write, REFLECTOR_SYSTEM, user, 400)
            rec = {"episode": short, "outcome": outcome(e), "prompt": user, "raw": raw, "json": refl,
                   "tries": tries, "seconds": round(time.time() - t0, 1)}
            rf.write(json.dumps(rec, ensure_ascii=False) + "\n")
            rf.flush()
            if refl is None:
                print(f"{i + 1}/{len(episodes)} {short}: Reflector JSON 실패", flush=True)
                continue
            for bid, tag in (refl.get("bullet_tags") or {}).items():
                if used.get(bid) and tag in ("helpful", "harmful", "neutral"):
                    tags_total.setdefault(bid, {"helpful": 0, "harmful": 0, "neutral": 0})[tag] += 1

            shown = {k: refl.get(k, "") for k in ("error_identification", "root_cause_analysis",
                                                  "correct_approach", "key_insight")}
            cuser = CURATOR_ASK.format(playbook=start_text, episode=short, outcome=outcome(e),
                                       reflection=json.dumps(shown, ensure_ascii=False, indent=1),
                                       max_len=MAX_CONTENT)
            t1 = time.time()
            cur, craw, ctries = ask(write, CURATOR_SYSTEM, cuser, 300)
            applied = []
            for op in (cur or {}).get("operations") or []:
                sec, content = op.get("section"), clean_content(op.get("content", ""))
                if op.get("type") != "ADD" or sec not in SECTIONS or not content:
                    applied.append({"op": op, "result": "무시: 형식"})
                    continue
                if len(content) > MAX_CONTENT:
                    content = content[:MAX_CONTENT]
                rule = split_rule(content) if sec == "strategies" else None
                act = action_key(rule[1]) if rule else None
                if sec == "strategies" and not act:
                    applied.append({"op": op, "result": "무시: 전략인데 행동(APPROACH·HIDE·MOVE_TO·EVADE)이 없음"})
                    continue
                if act:   # strategies become evidence; resolve() decides after the whole round
                    sit = match_situation(rule[0], pb.evidence) or situation_key(rule[0])
                    slot = pb.evidence.setdefault(sit, {}).setdefault(act, {"content": content, "episodes": []})
                    if short not in slot["episodes"]:
                        slot["episodes"].append(short)
                    if sit not in touched:
                        touched.append(sit)
                    applied.append({"op": op, "result": f"근거 [{sit}] {act}"})
                    continue
                dup = pb.similar(content)
                if dup:
                    applied.append({"op": op, "result": f"무시: {dup.id}와 거의 같음"})
                    continue
                b = pb.add(sec, content, short)
                applied.append({"op": op, "result": f"추가 {b.id}"})
            cf.write(json.dumps({"episode": short, "prompt": cuser, "raw": craw, "json": cur, "tries": ctries,
                                 "applied": applied, "seconds": round(time.time() - t1, 1)},
                                ensure_ascii=False) + "\n")
            cf.flush()
            added = [a["result"] for a in applied if a["result"].startswith(("추가", "근거"))]
            print(f"{i + 1}/{len(episodes)} {short} {outcome(e)}: {', '.join(added) or '추가 없음'} "
                  f"({rec['seconds'] + round(time.time() - t1, 1):.0f} s)", flush=True)

    resolve(pb, touched, args.agree, conflict_log)

    # Validator: counters for the bullets the planner used, then the prune rule
    val = [f"플래너가 쓴 플레이북: {args.used or '없음'} ({used.count()}개 항목)"]
    for bid, t in sorted(tags_total.items()):
        b = pb.get(bid)
        if b is None:
            continue
        b.helpful += t["helpful"]
        b.harmful += t["harmful"]
        val.append(f"{bid}: 이번 실행 helpful +{t['helpful']} harmful +{t['harmful']} neutral {t['neutral']} "
                   f"-> 누적 {b.helpful}/{b.harmful}")
    if args.prune == "harmful>helpful":
        gone = [b for b in pb.bullets if b.harmful > b.helpful]
        for b in gone:
            val.append(f"제거 {b.id} (helpful {b.helpful} < harmful {b.harmful}): {b.content}")
        pb.bullets = [b for b in pb.bullets if b not in gone]
        again = []
        for b in gone:   # a removed strategy's action no longer counts; decide its situation again
            if b.situation in pb.evidence and b.action:
                pb.evidence[b.situation].setdefault(b.action, {"content": b.content, "episodes": []})["pruned"] = True
                again.append(b.situation)
        if again:
            conflict_log.append("-- Validator 제거 후 다시 판정")
            resolve(pb, again, args.agree, conflict_log)
    (out / "validator.txt").write_text("\n".join(val) + "\n", encoding="utf-8")
    (out / "conflicts.txt").write_text(
        f"전략 판정 (한 행동이 그 상황을 제안한 에피소드의 {args.agree:.0%} 이상일 때만 추가)\n"
        + "\n".join(conflict_log or ["전략 제안 없음"]) + "\n", encoding="utf-8")
    (out / "gate.txt").write_text("\n".join(gate_log or ["제외한 에피소드 없음"]) + "\n", encoding="utf-8")
    pb.save(out / "playbook.json")
    (out / "playbook.md").write_text(pb.render(counters=False) + "\n", encoding="utf-8")
    (out / "playbook_full.md").write_text(pb.render() + "\n", encoding="utf-8")
    print(f"\n{pb.count()} bullets, {time.time() - t_all:.0f} s\n\n{pb.render()}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

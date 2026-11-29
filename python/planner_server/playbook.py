"""Playbook memory for the planner, after PREPING / ACE (11/29).

One round = one evaluation run of the planner (with or without a playbook) turned into an updated playbook:

  gate        skip episodes the planner could not have changed (the low-level policy failed on its own)
  Situation   for each situation (the event that triggered a decision, the instruction that was running, the
  Reflector   human's alert state, landed or not; see situations.py) with enough decisions: the decisions of the
              whole run counted by action, by target attribute and by what happened right after, plus examples
              -> JSON {situation, comparison, better_action, condition, confidence, rule}
  Reflector   one episode (trace + result + the playbook the planner used) -> JSON diagnosis
              {reasoning, error_identification, root_cause_analysis, correct_approach, key_insight, bullet_tags}
  Curator     playbook at the start of the round + that diagnosis -> {reasoning, operations: [{type: ADD, ...}]}
              (only new, non-redundant items; the script adds IDs and counters)
  Conflicts   strategies are '상황: ... → 행동: ...' in a fixed vocabulary (situations.RULE_FORMAT): situation tags,
              one subgoal, the target by attributes (no S/P numbers, no distances or times); others are rejected.
              Per situation: an accepted situation-level verdict decides; without one, the episode-level proposals
              decide when one action has at least --agree (0.6) of them; otherwise the situation is held and its
              evidence carried to the next round (playbook.json "evidence").
  Validator   after a run that used the playbook: helpful / harmful counts from the Reflector's bullet_tags;
              a bullet with harmful > helpful is removed (--prune). A removed strategy's action is excluded for
              its situation, which is then decided again.

Sections: strategies (situation -> action), pitfalls (what went wrong and what to avoid), env_facts (observed
facts about the human, hand, alert, low-level flight). Input is observable only (the planner's instruction
text, its own commands, the events and results that followed); never the hidden / reachable flags or another
planner's command.

Every step is saved under --out: gate.txt, situations.jsonl, reflections.jsonl, curations.jsonl, conflicts.txt,
validator.txt, playbook.json, playbook.md (what the planner will read) and playbook_full.md (with counters).

  python planner_server/playbook.py --run <...>/eval/vlm__val__p1s1__fixed0 --model models/Qwen3-VL-4B-Instruct \
      --out results/playbook/<time> [--playbook <previous playbook.json>] [--used <playbook.json the run used>]
"""
from __future__ import annotations

import argparse
import collections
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

from situations import RULE_FORMAT, SUBGOALS, TAG_ORDER, TAG_TEXT, canonical  # noqa: E402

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
    source: str = ""       # episode the insight came from, or "상황 단위"
    round: int = 1
    situation: str = ""    # strategies only: situation key and main subgoal of the action
    action: str = ""


@dataclass
class Playbook:
    bullets: List[Bullet] = field(default_factory=list)
    round: int = 1
    next_id: Dict[str, int] = field(default_factory=dict)
    # situation -> {action -> {"content": first wording, "episodes": [...]}}   (episode-level proposals)
    evidence: Dict[str, Dict[str, dict]] = field(default_factory=dict)
    # situation -> latest accepted situation-level verdict {action, rule, round, decisions, confidence, comparison}
    verdicts: Dict[str, dict] = field(default_factory=dict)
    # situation -> actions the Validator removed there
    pruned: Dict[str, List[str]] = field(default_factory=dict)

    @staticmethod
    def load(path: Optional[Path]) -> "Playbook":
        if not path or not Path(path).exists():
            return Playbook()
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        pb = Playbook([Bullet(**b) for b in d["bullets"]], d.get("round", 1), d.get("next_id", {}),
                      d.get("evidence", {}), d.get("verdicts", {}), d.get("pruned", {}))
        for sit, acts in pb.evidence.items():          # older files kept "pruned" inside the evidence
            for a, v in acts.items():
                if v.pop("pruned", False) and a not in pb.pruned.setdefault(sit, []):
                    pb.pruned[sit].append(a)
        return pb

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({"round": self.round, "next_id": self.next_id,
                                    "bullets": [asdict(b) for b in self.bullets], "evidence": self.evidence,
                                    "verdicts": self.verdicts, "pruned": self.pruned},
                                   ensure_ascii=False, indent=2), encoding="utf-8")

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

    def known_situations(self):
        return set(self.evidence) | set(self.verdicts)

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
GOAL = ("플래너는 사람에게 잡히지 않고 피부에 착지해 3초 동안 흡혈하는 것이 목표이고(90초 제한), 결정마다 "
        "APPROACH(피부)·HIDE(후보 지점)·MOVE_TO(후보 지점)·EVADE 중 하나를 고른다.")
SITUATION_SYSTEM = (
    "너는 모기 시뮬레이터 상위 플래너의 결정을 상황별로 비교하는 Reflector다. " + GOAL + " 아래는 한 실행에서 같은 "
    "상황에 놓였던 결정들을 행동별로 모은 것이다. 표의 숫자와 예시만 근거로 판단한다. 표본이 적거나 차이가 작으면 "
    "better_action을 \"없음\"으로 둔다.")
SITUATION_ASK = """직후 사건의 뜻: 손 움직임·잡힘은 위험, 경계 끝까지 무사·흡혈 성공은 좋음, 경계 시작은 사람이 모기를 알아챔, 지시 달성은 지시대로 도착함, 지시 시간 초과는 8초 안에 못 가서 시간을 잃음. 에피소드 결과는 그 뒤의 다른 결정에도 영향을 받는다.

이 상황에서 어떤 행동이 나았는지 비교해 JSON 하나만 출력한다(설명 문장 없이):
{{
  "situation": "{situation}",
  "comparison": "행동별 결과 차이를 숫자로 2문장 이내",
  "better_action": "APPROACH|HIDE|MOVE_TO|EVADE|없음",
  "condition": "그 행동이 특히 나았던 대상 속성이나 조건(없으면 빈 문자열)",
  "confidence": "high|medium|low",
  "rule": "규칙 한 문장. 형식: {rule_format}"
}}"""
REFLECTOR_SYSTEM = (
    "너는 모기 시뮬레이터 상위 플래너의 에피소드를 분석하는 Reflector다. " + GOAL + " 기록에 있는 사실만 근거로 "
    "분석한다. 플레이북은 고치지 않는다.")
REFLECTOR_ASK = """위 에피소드를 분석해 JSON 하나만 출력한다(설명 문장 없이). 필드:
{{
  "reasoning": "결과로 이어진 흐름을 2문장 이내로",
  "error_identification": "잘못된 결정(시각과 지시). 성공했다면 결과에 가장 도움이 된 결정",
  "root_cause_analysis": "그 결정이 왜 문제였는지(또는 왜 통했는지)",
  "correct_approach": "같은 상황에서 했어야 할 결정",
  "key_insight": "다음에 쓸 규칙 한 문장. 형식: {rule_format}",
  "bullet_tags": {tags_hint}
}}"""
CURATOR_SYSTEM = (
    "너는 모기 플래너의 플레이북을 관리하는 Curator다. Reflector의 분석을 보고, 플레이북에 아직 없는 새 내용만 "
    "추가한다. 이미 있는 항목과 뜻이 같으면 추가하지 않는다. 모든 상황에 똑같이 적용되는 규칙(예: 항상 숨어라)은 "
    "추가하지 않는다. 항목 ID와 횟수는 시스템이 붙이므로 내용에 쓰지 않는다.")
CURATOR_ASK = """[현재 플레이북]
{playbook}

[Reflector 분석: 에피소드 {episode}, 결과 {outcome}]
{reflection}

구역: strategies = 전략, pitfalls = 피해야 할 실수, env_facts = 관찰된 환경 사실.
전략 형식: {rule_format}.
어느 구역이든 피부·후보 번호(S1, P3 등)는 쓰지 않는다. 항목 하나는 {max_len}자 이내. 추가할 것이 없으면 operations를 빈 목록으로 둔다. JSON 하나만 출력한다:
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


# ---------------------------------------------------------------------------------------------- rule format
_PREFIX = re.compile(r"^\s*(\[?(str|pit|env)-\d+\]?\s*:?\s*)?(helpful=\d+\s*harmful=\d+\s*::\s*)?")
_RULE = re.compile(r"\s*상황\s*:\s*(.+?)\s*(?:→|->)\s*행동\s*:\s*(.+)", re.S)
_LOOSE = re.compile(r"(.+?(?:\s시|때|중))\s+(.+)", re.S)
# main subgoal of an action: the first one that is not negated ("EVADE 하지 않고", "숨기기 대신", ...)
_KEYWORDS = [("MOVE_TO", "MOVE_TO"), ("APPROACH", "APPROACH"), ("HIDE", "HIDE"), ("EVADE", "EVADE"),
             ("숨", "HIDE"), ("회피", "EVADE"), ("이동", "MOVE_TO"), ("접근", "APPROACH")]
_NEGATION = re.compile(r"^[^,.]{0,8}?(하지\s*않|하지\s*말|않도록|않고|말고|중단|대신|금지|필요\s*없)")
_IDS = re.compile(r"(?<![A-Za-z])[SP]\d+")
_NUMBERS = re.compile(r"\d+(?:\.\d+)?\s*(?:m|cm|초|%)")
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


def situation_tags(situation: str) -> frozenset:
    return frozenset(t for t, pat in TAG_TEXT if re.search(pat, situation))


def situation_key(situation: str) -> str:
    """'손 움직임 + 경계 중' when the wording names known moments, else the wording itself."""
    tags = situation_tags(situation)
    return canonical(tags) if tags else situation.strip()


def format_problem(section: str, content: str) -> Optional[str]:
    """Why a bullet breaks the fixed format, or None. Strategies must be situation tags -> one subgoal with the
    target by attributes; no section may name a skin or a candidate by its number."""
    if _IDS.search(content):
        return "번호(S/P) 포함"
    if section != "strategies":
        return None
    rule = split_rule(content)
    if not rule:
        return "'상황 → 행동' 형식 아님"
    if not situation_tags(rule[0]):
        return "상황이 정해진 말로 쓰이지 않음"
    if not action_key(rule[1]):
        return "행동(APPROACH·HIDE·MOVE_TO·EVADE)이 없음"
    if _NUMBERS.search(content):
        return "거리·시각 숫자 포함"
    return None


def _norm(s: str) -> str:
    for w in _STOP:
        s = s.replace(w, "")
    return s


def _tags_of_key(k: str) -> frozenset:
    parts = k.split(" + ")
    return frozenset(parts) if all(p in TAG_ORDER for p in parts) else frozenset()


def match_situation(situation: str, known) -> Optional[str]:
    """Existing situation key for this wording. Tagged situations meet by tags: the same tags, or one set inside
    the other (a narrower or broader wording of the same moment; the largest overlap wins, a tie stays apart).
    Untagged wordings meet by text similarity."""
    tags, key = situation_tags(situation), situation_key(situation)
    if key in known:
        return key
    if tags:
        scored = sorted(((len(kt & tags), k) for k in known for kt in [_tags_of_key(k)]
                         if kt and (kt <= tags or tags <= kt)), reverse=True)
        if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            return scored[0][1]
        return None
    best, score, n = None, 0.0, _norm(situation)
    for k in known:
        r = difflib.SequenceMatcher(None, _norm(k), n).ratio()
        if r > score:
            best, score = k, r
    return best if score >= SITUATION_MATCH else None


# ---------------------------------------------------------------------------------------------- conflicts
def decide(actions: Dict[str, dict], agree: float, pruned=()):
    """Winning action of one situation's episode-level proposals, or None when no action has `agree` of the
    episodes (pruned actions do not count)."""
    live = {a: v for a, v in actions.items() if a not in pruned}
    total = sum(len(v["episodes"]) for v in live.values())
    if not total:
        return None, 0.0
    a, v = max(live.items(), key=lambda kv: len(kv[1]["episodes"]))
    share = len(v["episodes"]) / total
    return (a if share >= agree else None), share


def counts(actions: Dict[str, dict], pruned=()) -> str:
    return ", ".join(f"{a} {len(v['episodes'])}" + (" (제거됨)" if a in pruned else "")
                     for a, v in sorted(actions.items(), key=lambda kv: -len(kv[1]["episodes"]))) or "없음"


def resolve(pb: Playbook, situations, agree: float, log: List[str], notes: Optional[Dict[str, str]] = None) -> None:
    """Add a strategy for each situation that is now decided; report the others. notes: why the situation
    Reflector's answer was not used, per situation."""
    for sit in situations:
        acts, pruned = pb.evidence.get(sit, {}), pb.pruned.get(sit, [])
        v = pb.verdicts.get(sit)
        head = f"[{sit}] 에피소드 제안: {counts(acts, pruned)}"
        if v:
            head += f" | 상황 단위: {v['action']}" + (" (제거됨)" if v["action"] in pruned else "")
        elif notes and sit in notes:
            head += f" | 상황 단위: 채택 안 함 ({notes[sit]})"
        head += " -> "
        if v and v["action"] not in pruned:
            win, content, src, why = v["action"], v["rule"], "상황 단위", f"상황 단위 판정 ({v['confidence']})"
        else:
            win, share = decide(acts, agree, pruned)
            content = acts[win]["content"] if win else ""
            if win and format_problem("strategies", content):   # evidence from before the format rule (11/29)
                log.append(head + f"보류: {win} {share:.0%}이지만 근거 문장이 형식 위반 "
                                  f"({format_problem('strategies', content)})")
                continue
            src = acts[win]["episodes"][0] if win else ""
            why = f"에피소드 제안 {share:.0%}"
            if not win:
                if not acts:
                    log.append(head + "판정 없음")
                elif share == 0.0:
                    log.append(head + "보류: 남은 행동 없음 (제거된 행동만 있음)")
                else:
                    log.append(head + f"보류: 가장 많은 행동이 {share:.0%} (< {agree:.0%})")
                cur = pb.strategy_for(sit)
                if cur is not None:
                    log[-1] += f", 기존 {cur.id}({cur.action}) 유지"
                continue
        cur = pb.strategy_for(sit)
        if cur is not None:
            log.append(head + (f"{cur.id}({cur.action}) 유지" if win == cur.action else
                               f"{cur.id}({cur.action}) 유지, 반대 근거 {win}가 우세 ({why}; 제거는 Validator가 정함)"))
            continue
        b = pb.add("strategies", content, src, sit, win)
        log.append(head + f"추가 {b.id}: {win} ({why})")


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


def check_verdict(obj: Optional[dict], rows) -> (Optional[str], str):
    """(action, '') when a situation-level answer is usable, else (None, reason)."""
    if obj is None:
        return None, "JSON 실패"
    act = str(obj.get("better_action", "")).strip().upper()
    if act not in SUBGOALS:
        return None, "나은 행동 없음"
    if str(obj.get("confidence", "")).lower() not in ("high", "medium"):
        return None, f"확신도 {obj.get('confidence')}"
    rule = clean_content(obj.get("rule", ""))
    problem = format_problem("strategies", rule)
    if problem:
        return None, f"규칙 형식: {problem}"
    if action_key(split_rule(rule)[1]) != act:
        return None, f"규칙의 행동({action_key(split_rule(rule)[1])})이 better_action({act})과 다름"
    n = sum(1 for r in rows if r.subgoal == act)
    if n < 3:
        return None, f"{act} 결정이 {n}개뿐"
    return act, ""


def main() -> int:
    import situations as S
    from lessons import Writer, load, outcome, trace
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="folder with episodes.csv and decisions.jsonl of one condition")
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--playbook", default=None, help="playbook.json to extend (default: start empty)")
    ap.add_argument("--used", default=None, help="playbook.json the planner used during this run (for bullet_tags)")
    ap.add_argument("--prune", default="harmful>helpful", help="Validator rule; 'none' keeps everything")
    ap.add_argument("--agree", type=float, default=0.6,
                    help="share of a situation's episode-level proposals one action needs to become a strategy")
    ap.add_argument("--min-decisions", type=int, default=5, help="situation Reflector: decisions in the situation")
    ap.add_argument("--min-each", type=int, default=3, help="situation Reflector: tries of at least two subgoals")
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
    t_all = time.time()

    gate_log, skip = [], set()
    for ep in sorted(episodes):
        why = gate(episodes[ep])
        if why:
            skip.add(ep.split("/")[-1])
            gate_log.append(f"{ep.split('/')[-1]} {outcome(episodes[ep])}: 제외 ({why})")

    # 1) situation Reflector: one call per situation with enough decisions to compare
    groups = S.collect(episodes, decisions, skip)
    decided_now, notes = [], {}
    with open(out / "situations.jsonl", "w", encoding="utf-8") as sf:
        todo = [(k, rows) for k, rows in sorted(groups.items(), key=lambda kv: -len(kv[1]))
                if S.eligible(rows, args.min_decisions, args.min_each)]
        todo_keys = {k for k, _ in todo}
        for k, rows in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            if k not in todo_keys:
                sf.write(json.dumps({"situation": k, "decisions": len(rows), "skipped": "비교할 표본 부족"},
                                    ensure_ascii=False) + "\n")
        for j, (k, rows) in enumerate(todo):
            user = S.table(k, rows) + "\n\n" + SITUATION_ASK.format(situation=k, rule_format=RULE_FORMAT)
            t0 = time.time()
            obj, raw, tries = ask(write, SITUATION_SYSTEM, user, 400)
            act, why = check_verdict(obj, rows)
            if act:
                pb.verdicts[k] = {"action": act, "rule": clean_content(obj["rule"])[:MAX_CONTENT],
                                  "round": pb.round, "decisions": len(rows),
                                  "confidence": str(obj.get("confidence")).lower(),
                                  "comparison": str(obj.get("comparison", ""))}
            else:
                notes[k] = why
                pb.verdicts.pop(k, None)  # the latest run's data no longer supports an older verdict
            decided_now.append(k)
            sf.write(json.dumps({"situation": k, "decisions": len(rows), "prompt": user, "raw": raw, "json": obj,
                                 "tries": tries, "accepted": act, "rejected": why,
                                 "seconds": round(time.time() - t0, 1)}, ensure_ascii=False) + "\n")
            sf.flush()
            print(f"상황 {j + 1}/{len(todo)} [{k}] {len(rows)}개: {act or '채택 안 함 (' + why + ')'} "
                  f"({time.time() - t0:.0f} s)", flush=True)

    # 2) episode Reflector + Curator
    tags_total, touched, conflict_log = {}, [], []
    start_text = pb.render() or "(비어 있음)"   # every Curator call of the round sees the same playbook
    with open(out / "reflections.jsonl", "w", encoding="utf-8") as rf, \
            open(out / "curations.jsonl", "w", encoding="utf-8") as cf:
        for i, ep in enumerate(sorted(episodes)):
            e, short = episodes[ep], ep.split("/")[-1]
            if short in skip:
                continue
            tr = trace(short, e, decisions.get(ep, []))
            tags_hint = ('{"플레이북 항목 ID": "helpful|harmful|neutral", ...}  '
                         "(이 에피소드의 결정에 영향을 준 항목만; 관계없으면 빈 객체 {})" if used_text else "{}")
            user = ((f"[플래너가 이번 실행에서 쓴 플레이북]\n{used_text}\n\n" if used_text else
                     "[플래너가 이번 실행에서 쓴 플레이북] 없음\n\n")
                    + f"[에피소드 기록]\n{tr}\n\n" + REFLECTOR_ASK.format(tags_hint=tags_hint, rule_format=RULE_FORMAT))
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
                                       rule_format=RULE_FORMAT, max_len=MAX_CONTENT)
            t1 = time.time()
            cur, craw, ctries = ask(write, CURATOR_SYSTEM, cuser, 300)
            applied = []
            for op in (cur or {}).get("operations") or []:
                sec, content = op.get("section"), clean_content(op.get("content", ""))
                if op.get("type") != "ADD" or sec not in SECTIONS or not content:
                    applied.append({"op": op, "result": "무시: 형식"})
                    continue
                content = content[:MAX_CONTENT]
                problem = format_problem(sec, content)
                if problem:
                    applied.append({"op": op, "result": f"무시: {problem}"})
                    continue
                if sec == "strategies":   # evidence only; resolve() decides after the whole round
                    sit_text, act_text = split_rule(content)
                    act = action_key(act_text)
                    sit = match_situation(sit_text, pb.known_situations()) or situation_key(sit_text)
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
            print(f"{i + 1}/{len(episodes)} {short} {outcome(e)}: "
                  f"{', '.join(a['result'] for a in applied) or '추가 없음'} "
                  f"({rec['seconds'] + round(time.time() - t1, 1):.0f} s)", flush=True)

    # 3) conflicts: decide every situation that got new evidence or a new verdict
    resolve(pb, list(dict.fromkeys(decided_now + touched)), args.agree, conflict_log, notes)

    # 4) Validator: counters for the bullets the planner used, then the prune rule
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
        for b in gone:   # a removed strategy's action no longer counts there; decide its situation again
            if b.situation and b.action:
                if b.action not in pb.pruned.setdefault(b.situation, []):
                    pb.pruned[b.situation].append(b.action)
                again.append(b.situation)
        if again:
            conflict_log.append("-- Validator 제거 후 다시 판정")
            resolve(pb, again, args.agree, conflict_log)

    (out / "conflicts.txt").write_text(
        "전략 판정: 상황 단위 판정이 있으면 그것으로, 없으면 에피소드 제안 중 한 행동이 "
        f"{args.agree:.0%} 이상일 때만 추가\n" + "\n".join(conflict_log or ["전략 제안 없음"]) + "\n", encoding="utf-8")
    (out / "validator.txt").write_text("\n".join(val) + "\n", encoding="utf-8")
    (out / "gate.txt").write_text("\n".join(gate_log or ["제외한 에피소드 없음"]) + "\n", encoding="utf-8")
    pb.save(out / "playbook.json")
    (out / "playbook.md").write_text(pb.render(counters=False) + "\n", encoding="utf-8")
    (out / "playbook_full.md").write_text(pb.render() + "\n", encoding="utf-8")
    print(f"\n{pb.count()} bullets, {time.time() - t_all:.0f} s\n\n{pb.render()}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

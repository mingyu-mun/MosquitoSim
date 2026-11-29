"""Playbook memory for the planner, after PREPING / ACE (11/29).

One round = one evaluation run of the planner (with or without a playbook) turned into an updated playbook:

  gate       skip episodes the planner could not have changed (the low-level policy failed on its own)
  Reflector  one episode (trace + result + the playbook the planner used) -> JSON diagnosis
             {reasoning, error_identification, root_cause_analysis, correct_approach, key_insight, bullet_tags}
  Curator    current playbook + that diagnosis -> {reasoning, operations: [{type: ADD, section, content}]}
             (only new, non-redundant items; the script adds IDs and counters)
  Validator  after a run that used the playbook: helpful / harmful counts from the Reflector's bullet_tags;
             a bullet with harmful > helpful is removed (rule can change later: --prune)

Sections: strategies (situation -> action), pitfalls (what went wrong and what to avoid), env_facts (observed
facts about the human, hand, alert, low-level flight). Input is observable only (episode results + the
planner's own decisions); never the hidden / reachable flags or another planner's command.

Every step is saved under --out: gate.txt, reflections.jsonl, curations.jsonl, validator.txt, playbook.json,
playbook.md (what the planner will read) and playbook_full.md (with counters).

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


@dataclass
class Playbook:
    bullets: List[Bullet] = field(default_factory=list)
    round: int = 1
    next_id: Dict[str, int] = field(default_factory=dict)

    @staticmethod
    def load(path: Optional[Path]) -> "Playbook":
        if not path or not Path(path).exists():
            return Playbook()
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return Playbook([Bullet(**b) for b in d["bullets"]], d.get("round", 1), d.get("next_id", {}))

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({"round": self.round, "next_id": self.next_id,
                                    "bullets": [asdict(b) for b in self.bullets]}, ensure_ascii=False, indent=2),
                        encoding="utf-8")

    def count(self) -> int:
        return len(self.bullets)

    def get(self, bid: str) -> Optional[Bullet]:
        return next((b for b in self.bullets if b.id == bid), None)

    def add(self, section: str, content: str, source: str) -> Bullet:
        prefix = SECTIONS[section][0]
        n = self.next_id.get(prefix, 1)
        self.next_id[prefix] = n + 1
        b = Bullet(f"{prefix}-{n:03d}", section, content, source=source, round=self.round)
        self.bullets.append(b)
        return b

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
    "추가하지 않는다. 항목 ID와 횟수는 시스템이 붙이므로 내용에 쓰지 않는다.")
CURATOR_ASK = """[현재 플레이북]
{playbook}

[Reflector 분석: 에피소드 {episode}, 결과 {outcome}]
{reflection}

구역: strategies = '상황: ... → 행동: ...' 형식의 전략, pitfalls = 피해야 할 실수, env_facts = 관찰된 환경 사실.
항목 하나는 {max_len}자 이내. 추가할 것이 없으면 operations를 빈 목록으로 둔다. JSON 하나만 출력한다:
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

    gate_log, tags_total = [], {}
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
            cuser = CURATOR_ASK.format(playbook=pb.render() or "(비어 있음)", episode=short, outcome=outcome(e),
                                       reflection=json.dumps(shown, ensure_ascii=False, indent=1),
                                       max_len=MAX_CONTENT)
            t1 = time.time()
            cur, craw, ctries = ask(write, CURATOR_SYSTEM, cuser, 300)
            applied = []
            for op in (cur or {}).get("operations") or []:
                sec, content = op.get("section"), str(op.get("content", "")).strip()
                if op.get("type") != "ADD" or sec not in SECTIONS or not content:
                    applied.append({"op": op, "result": "무시: 형식"})
                    continue
                if len(content) > MAX_CONTENT:
                    content = content[:MAX_CONTENT]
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
            added = [a["result"] for a in applied if a["result"].startswith("추가")]
            print(f"{i + 1}/{len(episodes)} {short} {outcome(e)}: {', '.join(added) or '추가 없음'} "
                  f"({rec['seconds'] + round(time.time() - t1, 1):.0f} s)", flush=True)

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
    (out / "validator.txt").write_text("\n".join(val) + "\n", encoding="utf-8")
    (out / "gate.txt").write_text("\n".join(gate_log or ["제외한 에피소드 없음"]) + "\n", encoding="utf-8")
    pb.save(out / "playbook.json")
    (out / "playbook.md").write_text(pb.render(counters=False) + "\n", encoding="utf-8")
    (out / "playbook_full.md").write_text(pb.render() + "\n", encoding="utf-8")
    print(f"\n{pb.count()} bullets, {time.time() - t_all:.0f} s\n\n{pb.render()}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

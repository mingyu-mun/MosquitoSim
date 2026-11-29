"""Situation-level view of one evaluation run, for the rule writer (rules.py, 11/29).

Every planner decision is put in a situation (the event that triggered it, the instruction that was running, the
human's alert state, whether the mosquito was landed) and its action is described by room-independent attributes
of its target (body part, nearest skin, high / low spot, far from / near the head, ...). For each situation the
decisions are counted by action and by what happened right after (the next event, or the end of the episode).

Only what the planner itself saw is used: the instruction text, the planner's command and the events that
followed. The logged privileged fields (candidate 'hidden' / 'reachable', rule_command, rule_masked_command) are
never read.
"""
from __future__ import annotations

import collections
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

SUBGOALS = ("APPROACH", "HIDE", "MOVE_TO", "EVADE")

# event -> situation tag; the first event in this order names the decision's moment
EVENT_TAG = [("hand_active", "손 움직임"), ("alert_start", "경계 시작"), ("collision", "충돌"), ("hide_stale", "숨은 곳에서 경계 지속"),
             ("alert_end", "경계 끝"), ("subgoal_timeout", "지시 시간 초과"), ("subgoal_achieved", "지시 달성"),
             ("episode_start", "에피소드 시작")]
RUNNING_TAG = {"APPROACH": "접근 지시", "HIDE": "숨기 지시", "MOVE_TO": "이동 지시", "EVADE": "회피 지시"}
# what happened after a decision: the next decision's event
AFTER = [("hand_active", "손 움직임"), ("alert_start", "경계 시작"), ("collision", "충돌"), ("alert_end", "경계 끝까지 무사"),
         ("hide_stale", "숨은 곳에서 경계 지속"), ("subgoal_timeout", "지시 시간 초과"),
         ("subgoal_achieved", "지시 달성")]

# Situation tags in one fixed order (keys are the tags joined with " + ")
TAG_ORDER = ["에피소드 시작", "경계 시작", "경계 끝", "손 움직임", "충돌", "숨은 곳에서 경계 지속", "지시 시간 초과", "지시 달성",
             "접근 지시", "숨기 지시", "이동 지시", "회피 지시", "평온", "경계 중", "착지 중"]


def canonical(tags) -> str:
    return " + ".join(t for t in TAG_ORDER if t in set(tags))


GOOD_AFTER = {"경계 끝까지 무사", "지시 달성", "에피소드 끝: 흡혈 성공"}
BAD_AFTER = {"손 움직임", "경계 시작", "충돌", "지시 시간 초과", "숨은 곳에서 경계 지속", "에피소드 끝: 잡힘",
             "에피소드 끝: 90초 시간 초과"}

# Words for situations and targets that map to what the planner reads in its own instruction
SITUATION_WORDS = ("에피소드 시작, 평온, 경계 시작, 경계 중, 경계 끝, 손이 움직임, 지시 시간 초과, 지시 달성, 착지 중(흡혈 중), "
                   "숨은 곳에서 경계 지속, 착지 실패로 표시된 피부, 사람이 걷는 중, "
                   "이미지로 판단하는 말: 사람이 모기 쪽을 봄 / 다른 쪽을 봄")
TARGET_WORDS = ("피부: 부위 이름(머리, 왼팔, 오른팔, 왼쪽 종아리, 오른쪽 종아리), 가장 가까운 피부, 착지 실패로 표시되지 않은 피부. "
                "후보 지점: 높은 곳 / 낮은 곳, 머리에서 먼 편 / 가까운 편, 모기에서 가까운 편 / 먼 편, 지금 숨은 곳 / 다른 곳. "
                "이미지로 판단하는 말: 사람 시야 밖 / 시야 안, 가구 뒤, 사람 등 뒤 쪽")

_RE_SKIN = re.compile(r"(S\d) ([^,\d]+?) ([\d.]+)m(\(착지 실패\))?")
_RE_CAND = re.compile(r"(P\d+) ([\d.]+)m / ([\d.]+)m / ([\d.]+)m(\(지금 숨은 곳\))?")
HIGH_SPOT = 1.0   # m above the floor


def _f(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


@dataclass
class View:
    alert: Optional[bool]
    walking: bool
    hand: bool
    landed: bool
    skins: List[Tuple[str, str, float, bool]]            # id, name, dist, failed
    cands: List[Tuple[str, float, float, float, bool]]   # id, dist, head_dist, height, current hiding spot


def view_of(instr: str) -> View:
    """The planner's own instruction text, parsed."""
    instr = instr or ""
    alert = None
    m = re.search(r"사람: ([^\n.]*)", instr)
    who = m.group(1) if m else ""
    if "경계 중" in who:
        alert = True
    elif "평온" in who:
        alert = False
    line = re.search(r"피부: ([^\n]*)", instr)
    skins = [(a, b.strip(), float(c), bool(d)) for a, b, c, d in _RE_SKIN.findall(line.group(1) if line else "")]
    line = re.search(r"후보 지점[^:]*: ([^\n]*)", instr)
    cands = [(a, float(b), float(c), float(d), bool(e))
             for a, b, c, d, e in _RE_CAND.findall(line.group(1) if line else "")]
    return View(alert, "걷는 중" in who, "손: 움직이는 중" in instr, "모기: 착지 중" in instr, skins, cands)


def situation_tags(d: dict, v: View) -> List[str]:
    events = d.get("events") or []
    ev, tag = next(((e, t) for e, t in EVENT_TAG if e in events), (None, None))
    tags = [tag] if tag else []
    if ev in ("subgoal_timeout", "subgoal_achieved"):
        running = (d.get("current_command") or {}).get("subgoal")
        if running in RUNNING_TAG:
            tags.append(RUNNING_TAG[running])
    if ev in ("episode_start", "subgoal_timeout", "subgoal_achieved") and v.alert is not None:
        tags.append("경계 중" if v.alert else "평온")
    if v.landed:
        tags.append("착지 중")
    return tags


def _third(values: List[float], x: float, low: str, high: str) -> Optional[str]:
    s = sorted(values)
    if len(s) < 3:
        return None
    i = s.index(x)
    return low if i < len(s) / 3 else high if i >= 2 * len(s) / 3 else None


def target_attrs(cmd: Optional[dict], v: View) -> List[str]:
    sg, tg = (cmd or {}).get("subgoal"), (cmd or {}).get("target")
    attrs: List[str] = []
    if sg == "APPROACH":
        skin = next((s for s in v.skins if s[0] == tg), None)
        if skin:
            attrs.append(skin[1])
            live = [s[2] for s in v.skins if not s[3]]
            if skin[3]:
                attrs.append("착지 실패한 피부")
            elif live and skin[2] <= min(live) + 1e-6:
                attrs.append("가장 가까운 피부")
    elif sg in ("HIDE", "MOVE_TO"):
        p = next((c for c in v.cands if c[0] == tg), None)
        if p:
            attrs.append("높은 곳" if p[3] >= HIGH_SPOT else "낮은 곳")
            for word in (_third([c[2] for c in v.cands], p[2], "머리에서 가까운 편", "머리에서 먼 편"),
                         _third([c[1] for c in v.cands], p[1], "모기에서 가까운 편", "모기에서 먼 편")):
                if word:
                    attrs.append(word)
            if p[4]:
                attrs.append("지금 숨은 곳")
    return attrs


def describe_action(cmd: Optional[dict], v: View) -> str:
    sg = (cmd or {}).get("subgoal")
    if sg not in SUBGOALS:
        return "형식 오류"
    attrs = target_attrs(cmd, v)
    return sg + (f"({', '.join(attrs)})" if attrs else "")


def episode_result(e: dict) -> str:
    return "흡혈 성공" if e.get("success") == "True" else "잡힘" if e.get("caught") == "True" else "90초 시간 초과"


def after(ds: List[dict], i: int, e: dict) -> Tuple[str, float]:
    t = _f(ds[i].get("sim_time"))
    if i + 1 < len(ds):
        nxt = ds[i + 1]
        evs = nxt.get("events") or []
        label = next((lab for k, lab in AFTER if k in evs), "다음 결정")
        return label, _f(nxt.get("sim_time")) - t
    return f"에피소드 끝: {episode_result(e)}", _f(e.get("sim_time")) - t


@dataclass
class Decision:
    episode: str
    situation: str
    subgoal: str
    action: str           # subgoal with target attributes
    attrs: List[str]
    state: str            # the moment, in words
    after: str
    after_s: float
    caught_10s: bool
    result: str           # episode result
    images: List[str] = field(default_factory=list)   # what the planner saw (mosquito view, overviews)
    sim_time: float = 0.0

    def good(self) -> Optional[bool]:
        """Did the decision end well right after? None when the next event says little either way."""
        if self.caught_10s or self.after in BAD_AFTER:
            return False
        return True if self.after in GOOD_AFTER else None


def collect(episodes: Dict[str, dict], decisions: Dict[str, List[dict]], skip=()) -> Dict[str, List[Decision]]:
    """situation key -> decisions in it. Episodes in `skip` (the gate's) are left out."""
    from runs import state_of
    out: Dict[str, List[Decision]] = collections.defaultdict(list)
    for ep, ds in decisions.items():
        short = ep.split("/")[-1]
        if ep not in episodes or short in skip:
            continue
        e = episodes[ep]
        end = _f(e.get("sim_time"))
        for i, d in enumerate(ds):
            v = view_of(d.get("instruction"))
            key = canonical(situation_tags(d, v))
            if not key:
                continue
            cmd = d.get("command") or {}
            sg = cmd.get("subgoal") if cmd.get("subgoal") in SUBGOALS else "형식 오류"
            lab, dt = after(ds, i, e)
            out[key].append(Decision(short, key, sg, describe_action(cmd, v), target_attrs(cmd, v),
                                     state_of(d.get("instruction") or ""), lab, dt,
                                     e.get("caught") == "True" and end - _f(d.get("sim_time")) <= 10.0,
                                     episode_result(e), list(d.get("images") or []), _f(d.get("sim_time"))))
    return dict(out)


def eligible(rows: List[Decision], min_decisions: int = 5, min_each: int = 3) -> bool:
    """Enough decisions, and at least two subgoals tried min_each times, to compare anything."""
    n = collections.Counter(r.subgoal for r in rows if r.subgoal in SUBGOALS)
    return len(rows) >= min_decisions and sum(1 for c in n.values() if c >= min_each) >= 2


def _counts(rows: List[Decision], key) -> str:
    return ", ".join(f"{k} {v}" for k, v in collections.Counter(key(r) for r in rows).most_common())


def table(key: str, rows: List[Decision], samples: int = 2, min_attr: int = 3) -> str:
    """Counts by action and by target attribute, plus a few example decisions per action."""
    eps = len({r.episode for r in rows})
    lines = [f"[상황] {key} (결정 {len(rows)}개, 에피소드 {eps}개)",
             "행동 | 결정 수 | 직후 사건 | 10초 안에 잡힘 | 에피소드 결과"]
    by = collections.defaultdict(list)
    for r in rows:
        by[r.subgoal].append(r)
    for sg, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        lines.append(f"{sg} | {len(rs)} | {_counts(rs, lambda r: r.after)} | {sum(r.caught_10s for r in rs)} | "
                     f"{_counts(rs, lambda r: r.result)}")
        attrs = collections.Counter(a for r in rs for a in r.attrs)
        for a, n in attrs.most_common():
            if n >= min_attr and n < len(rs):
                sub = [r for r in rs if a in r.attrs]
                lines.append(f"  └ {a} | {n} | {_counts(sub, lambda r: r.after)} | {sum(r.caught_10s for r in sub)} |")
    lines.append("[예시]")
    for sg, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        for r in sorted(rs, key=lambda r: r.episode)[:samples]:
            lines.append(f"- {r.episode}: {r.state} → {r.action} → {r.after_s:.1f}초 뒤 {r.after} | 에피소드: {r.result}")
    return "\n".join(lines)


def contrast(rows: List[Decision], have_image=None) -> Optional[Tuple[Decision, Decision]]:
    """A decision that ended well and one that ended badly, with the same subgoal in the same situation (the
    subgoal tried most often that has both), so the planner's images of the two can be compared."""
    have_image = have_image or (lambda d: bool(d.images))
    by = collections.defaultdict(list)
    for r in rows:
        if r.subgoal in SUBGOALS and have_image(r):
            by[r.subgoal].append(r)
    for sg, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        rs = sorted(rs, key=lambda r: (r.episode, r.sim_time))
        # the clearest cases first: a calm-down or a meal over merely arriving; a hand, a catch or a lost
        # instruction over the clock simply running out
        good = sorted((r for r in rs if r.good() is True), key=lambda r: r.after == "지시 달성")
        order = {"에피소드 끝: 잡힘": 0, "손 움직임": 0, "경계 시작": 1, "숨은 곳에서 경계 지속": 1,
                 "지시 시간 초과": 2, "에피소드 끝: 90초 시간 초과": 3}
        bad = sorted((r for r in rs if r.good() is False), key=lambda r: (0 if r.caught_10s else order.get(r.after, 2)))
        good, bad = (good[0] if good else None), (bad[0] if bad else None)
        if good and bad:
            return good, bad
    return None

"""Arena planner (11/30): one configurable VLM planner, many candidate variants.

A candidate is a JSON config (scripts/arena/candidates.py writes them). Every
variant works only from what a non-oracle planner may know:

- the instruction Unity rendered,
- the planner images (mosquito view + four overview corners with S/P labels and the red M),
- the masked planner view (StateDescriber.PlannerView: the same facts as the instruction),
- the trigger events of the request (episode_start, alert_start, alert_end, hand_active,
  subgoal_achieved, subgoal_timeout, hide_stale), all of which the mosquito itself observes,
- the planner's own earlier requests and answers in the same episode.

Never: candidate hidden / clear_path / reachable / near_trap, skin covered, positions, alert duration,
or anything else from the raw request that only the oracle rule reads. ``sanitize_meta`` drops every key
outside the masked view's whitelist (mosquitosim.masked_rule.VIEW_KEYS), so a variant cannot read them
even by mistake.

Config keys (all optional; {} is the a0 baseline: Unity's instruction, five images, greedy JSON):

  system     list of extra system blocks: rules, goal, hide_guide, spatial_guide, image_guide,
             fewshot, fewshot_timeout, memory:<file>
  lang       "ko" (default) | "en": English system prompt and instruction (rendered from the view)
  instr      list of instruction additions: events, progress, progress_hint, history, lean, options
             (any of them makes the instruction re-rendered from the view; "unity" keeps Unity's text)
  images     {"select": all|none|mosq|over|over_m|mosq+over_m|mosq+over2_m,
              "when": always|alert|threat|timeout|notcalm, "grid": bool, "captions": bool,
              "ring_m": bool, "bg": "keep"|"grey", "scale": float}
  decode     {"mode": greedy|cot|vote|describe|describe_text, "max_new": int, "n": int, "temp": float}
  fallback   "none" (default: invalid answers keep the current command) | "nearest"
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mosquitosim.masked_rule import POINT_KEYS, SKIN_KEYS, VIEW_KEYS  # noqa: E402
from mosquitosim.subgoals import parse_planner_output  # noqa: E402

ALLOWED_EVENTS = {"episode_start", "alert_start", "alert_end", "hand_active", "subgoal_achieved",
                  "subgoal_timeout", "hide_stale", "hide_scenario"}


def sanitize_meta(meta: Optional[dict]) -> dict:
    """Keep only the masked view and the observable events."""
    meta = meta or {}
    view = meta.get("view") or {}
    clean = {k: v for k, v in view.items() if k in VIEW_KEYS}
    clean["skins"] = [{k: v for k, v in s.items() if k in SKIN_KEYS} for s in view.get("skins") or []]
    clean["candidates"] = [{k: v for k, v in p.items() if k in POINT_KEYS} for p in view.get("candidates") or []]
    return {
        "episode": str(meta.get("episode", "")),
        "decision": int(meta.get("decision", 0) or 0),
        "events": [e for e in meta.get("events") or [] if e in ALLOWED_EVENTS],
        "view": clean if view else None,
    }


# --------------------------------------------------------------------------- text
SYS_BASE_KO = (
    "너는 모기 시뮬레이터의 상위 플래너다. 모기는 사람에게 잡히지 않고 피부에 착지해 "
    "흡혈하려 한다. 하위 정책이 실제 비행을 맡고, 너는 다음 지시 하나만 고른다.\n"
    "- APPROACH(피부 ID): 그 피부로 가서 착지하고 흡혈한다.\n"
    "- HIDE(후보 지점 ID): 사람 눈에 보이지 않는 곳으로 가서 멈춘다.\n"
    "- MOVE_TO(후보 지점 ID): 그 지점으로 이동한다. 장애물을 돌아갈 때 쓴다.\n"
    "- EVADE: 다가오는 손에서 멀어진다.\n"
    "'착지 실패'로 표시된 피부는 이번 에피소드에 시간 안에 닿지 못한 곳이다. 다른 피부나 돌아가는 길을 고른다.\n"
)
SYS_BASE_EN = (
    "You are the high-level planner of a mosquito simulator. The mosquito wants to land on a skin patch and "
    "feed without being caught by the human. A low-level policy flies; you only choose the next command.\n"
    "- APPROACH(skin ID): fly to that skin, land and feed.\n"
    "- HIDE(point ID): fly to a spot the human cannot see and stay there.\n"
    "- MOVE_TO(point ID): fly to that point; use it to go around obstacles.\n"
    "- EVADE: move away from an approaching hand.\n"
    "A skin marked 'failed' could not be reached in time earlier in this episode; choose another skin or a detour.\n"
)
OUT_ONLY = {"ko": "설명 없이 JSON 한 줄만 출력한다.", "en": "Output one JSON line only, no explanation."}

BLOCKS = {
    "ko": {
        "rules": "[판단 규칙]\n- 손이 '움직이는 중'이면 EVADE를 고른다.\n"
                 "- 사람이 '평온'하면 숨지 말고 APPROACH로 피부에 접근한다. HIDE는 사람이 '경계 중'일 때만 쓴다.\n"
                 "- 이미지는 어느 피부나 지점으로 갈지 고를 때 참고하고, 위험 판단은 글로 된 상황을 따른다.",
        "goal": "[목표] 성공은 90초 안에 피부에 착지해 흡혈을 끝내는 것뿐이다. 숨어 있거나 떠돌기만 하면 시간 초과로 실패한다. "
                "사람이 평온할 때가 흡혈할 기회다. 경계 중에 사람 눈에 띄거나 손에 닿으면 잡혀서 실패한다.",
        "hide_guide": "[숨을 곳 고르는 법] 사람 눈은 머리에 있다. 사람 머리로부터 먼 지점, 낮은 지점(높이 1m 이하), "
                      "그리고 그림에서 사람과 그 지점 사이에 가구나 벽이 있는 지점이 잘 숨겨진다. 모기에서 너무 먼 곳은 가는 동안 들킨다.",
        "spatial_guide": "[그림 읽는 법] 전경 그림은 방의 네 위쪽 모서리에서 내려다본 것이다. 빨간 M이 모기, 하늘색 S가 피부, 노란 P가 후보 지점이다. "
                         "같은 물체를 여러 그림에서 찾아 위치를 맞춘다. M과 목표 사이에 가구가 있으면 곧장 날아가면 막힌다. "
                         "그때는 가구를 돌아가는 쪽의 P로 MOVE_TO 한 다음 APPROACH 한다.",
        "image_guide": "[그림 사용] 그림은 위험을 판단하는 데 쓰지 말고, 길이 막혔는지와 숨을 곳을 고를 때만 참고한다.",
        "world": "[이 세계의 규칙]\n"
                 "- 한 에피소드는 90초다. 피부에 착지한 뒤 3초 동안 머물러 흡혈을 마치면 성공이다. 90초 안에 못 하면 실패(시간 초과)다.\n"
                 "- 사람의 손이 모기에 닿으면 잡혀서 실패다. 손은 사람이 모기를 보고 있을 때, 모기가 손 닿는 거리(약 0.9m) 안에 있으면 휘두른다.\n"
                 "- 사람은 다음 때 모기를 알아채고 '경계 중'이 된다: 모기가 머리 0.5m 안에서 윙윙거릴 때, 평온한 사람의 얼굴 앞 2m 안에서 눈에 띌 때, "
                 "흡혈 중에 물린 것을 느낄 때(1초마다 일정 확률). 경계는 1.5~2.5초 이어지고, 그동안 사람은 멈춰 서서 고개를 좌우로 돌리며 둘러본다. "
                 "시야(머리 방향 ±60°) 안에 가려지지 않은 모기가 있으면 계속 지켜보고 경계가 다시 시작되며, 손이 닿으면 휘두른다. 가구나 벽 뒤에 가려져 있으면 보지 못한다.\n"
                 "- 지시는 하위 비행 정책이 수행한다. APPROACH와 MOVE_TO는 목표까지 곧장 직선으로 날아가므로, 가는 길에 가구나 벽이 있으면 막힌다. "
                 "HIDE는 장애물을 돌아가는 길로 그 지점까지 가서 머문다. EVADE는 손에서 멀어진다.\n"
                 "- 지시마다 8초 제한이 있다. 8초 안에 끝나지 않으면 '시간 초과' 사건이 생기고, APPROACH였다면 그 피부는 '착지 실패'로 표시된다.\n"
                 "- 너는 다음 사건이 생길 때만 호출된다: 에피소드 시작, 경계 시작·끝, 손이 움직이기 시작함, 지시 완료, 지시 시간 초과, 숨은 곳에서 경계가 오래 이어짐.\n"
                 "[상황 설명 읽는 법] 피부와 후보 지점의 거리는 모기로부터의 직선거리다. 후보 지점은 '모기로부터 / 사람 머리로부터 / 바닥에서의 높이' 순서다.",
        "fewshot": "[예시]\n상황: 사람 평온, 손 쉬는 중, 가장 가까운 피부 S3 →{\"subgoal\": \"APPROACH\", \"target\": \"S3\"}\n"
                   "상황: 사람 경계 중, 손 쉬는 중 → 사람 머리로부터 멀고 낮은 지점: {\"subgoal\": \"HIDE\", \"target\": \"P4\"}\n"
                   "상황: 손 움직이는 중 0.6m → {\"subgoal\": \"EVADE\"}\n"
                   "상황: 숨은 뒤 경계가 끝나 평온 → {\"subgoal\": \"APPROACH\", \"target\": \"S2\"}",
        "fewshot_timeout": "상황: APPROACH S1이 시간 초과(직선 길이 막힘) → 가구를 돌아가는 지점으로: {\"subgoal\": \"MOVE_TO\", \"target\": \"P6\"}, "
                           "그 지점에 도착하면 다시 {\"subgoal\": \"APPROACH\", \"target\": \"S1\"}",
    },
    "en": {
        "rules": "[Decision rules]\n- If the hand is 'moving', choose EVADE.\n"
                 "- If the human is 'calm', do not hide: APPROACH a skin. Use HIDE only while the human is 'alert'.\n"
                 "- Use the images to choose which skin or point to go to; judge danger from the text.",
        "goal": "[Goal] Success means landing on a skin and finishing feeding within 90 s. Hiding or wandering ends in a timeout, "
                "which is a failure. A calm human is the chance to feed. Being seen while the human is alert, or touched by the hand, is a catch.",
        "hide_guide": "[Choosing a hiding spot] The human sees from the head. Good spots are far from the head, low (1 m or lower), "
                      "and have furniture or a wall between the human and the spot in the images. Spots far from the mosquito take long to reach.",
        "spatial_guide": "[Reading the images] The overview images look down from the four upper corners of the room. The red M is the mosquito, "
                         "cyan S labels are skins, yellow P labels are points. Match the same objects across images. If furniture lies between M "
                         "and the target, a straight flight gets blocked: MOVE_TO a P on the way around it, then APPROACH.",
        "image_guide": "[Using images] Do not judge danger from the images; use them only to see whether a path is blocked and where to hide.",
        "world": "[Rules of this world]\n"
                 "- An episode lasts 90 s. Landing on a skin and staying 3 s to finish feeding is success. Not feeding within 90 s is a failure (timeout).\n"
                 "- If the human's hand touches the mosquito it is caught (failure). The hand swings when the human is looking at the mosquito and it is within reach (about 0.9 m).\n"
                 "- The human becomes 'alert' when the mosquito buzzes within 0.5 m of the head, when a calm human sees it in front of the face within 2 m, "
                 "or when the human feels a bite while it feeds (a chance every second). An alert lasts 1.5-2.5 s; the human stands still and sweeps the head left and right. "
                 "A mosquito in the field of view (+-60 deg of the head direction) with nothing in between is watched, the alert restarts, and the hand swings if it can reach. "
                 "Behind furniture or a wall the mosquito is not seen.\n"
                 "- A low-level flight policy carries out commands. APPROACH and MOVE_TO fly in a straight line to the target, so furniture or walls on the way block them. "
                 "HIDE takes a path around obstacles to the point and stays there. EVADE moves away from the hand.\n"
                 "- Every command has an 8 s limit. If it is not done in 8 s a 'timed out' event follows, and a skin that APPROACH could not reach is marked 'failed'.\n"
                 "- You are called only on events: episode start, alert start / end, the hand starts moving, command completed, command timed out, a long alert while hiding.\n"
                 "[Reading the situation] Distances of skins and points are straight-line distances from the mosquito. Points list: from the mosquito / from the human's head / height above the floor.",
        "fewshot": "[Examples]\nHuman calm, hand resting, nearest skin S3 ->{\"subgoal\": \"APPROACH\", \"target\": \"S3\"}\n"
                   "Human alert, hand resting -> a point far from the head and low: {\"subgoal\": \"HIDE\", \"target\": \"P4\"}\n"
                   "Hand moving 0.6 m away -> {\"subgoal\": \"EVADE\"}\n"
                   "Alert ended after hiding, human calm -> {\"subgoal\": \"APPROACH\", \"target\": \"S2\"}",
        "fewshot_timeout": "APPROACH S1 timed out (straight path blocked) -> a point around the furniture: {\"subgoal\": \"MOVE_TO\", \"target\": \"P6\"}, "
                           "after arriving, {\"subgoal\": \"APPROACH\", \"target\": \"S1\"} again",
    },
}

EVENT_TEXT = {
    "ko": {"episode_start": "에피소드가 시작됐다.", "alert_start": "사람이 모기 소리를 듣고 경계하기 시작했다. 이제 눈에 띄면 잡힌다.",
           "alert_end": "사람의 경계가 끝나 다시 평온해졌다.", "hand_active": "사람의 손이 움직이기 시작했다.",
           "subgoal_achieved": "직전 지시를 마쳤다(도착 또는 착지).",
           "subgoal_timeout": "직전 지시가 시간 안에 끝나지 않았다. 곧장 가는 길이 막혔거나 너무 멀다.",
           "hide_stale": "숨은 곳에 오래 있었는데도 사람이 계속 경계 중이다."},
    "en": {"episode_start": "The episode started.", "alert_start": "The human heard the mosquito and became alert. Being seen now means being caught.",
           "alert_end": "The alert ended; the human is calm again.", "hand_active": "The human's hand started moving.",
           "subgoal_achieved": "The last command was completed (arrived or landed).",
           "subgoal_timeout": "The last command did not finish in time. The straight way is blocked or too long.",
           "hide_stale": "The mosquito has been hiding for a while and the human is still alert."},
}

SKIN_EN = {"머리": "head", "왼팔": "left arm", "오른팔": "right arm", "왼쪽 종아리": "left calf", "오른쪽 종아리": "right calf",
           "목": "neck", "얼굴": "face", "왼손": "left hand", "오른손": "right hand"}


def _f(x) -> str:
    return f"{float(x):.1f}"


def _cmd_str(c: Optional[dict]) -> str:
    if not c:
        return "없음"
    sg = c.get("subgoal") or c.get("Subgoal") or "?"
    t = c.get("target")
    return f"{sg} {t}" if t else str(sg)


class EpisodeLog:
    """The planner's own past requests and answers per episode (no simulator internals)."""

    def __init__(self) -> None:
        self.data: Dict[str, List[dict]] = defaultdict(list)
        self.lock = threading.Lock()

    def past(self, episode: str) -> List[dict]:
        with self.lock:
            return list(self.data.get(episode, []))

    def add(self, episode: str, entry: dict) -> None:
        with self.lock:
            self.data[episode].append(entry)
            if len(self.data) > 400:  # finished episodes are never asked about again
                for k in list(self.data)[:200]:
                    del self.data[k]


def target_dist(view: dict, cmd: Optional[dict]) -> Optional[float]:
    if not view or not cmd or not cmd.get("target"):
        return None
    t = cmd["target"]
    for s in view.get("skins") or []:
        if s.get("id") == t:
            return float(s["dist"])
    for p in view.get("candidates") or []:
        if p.get("id") == t:
            return float(p["dist"])
    return None


def render_instruction(view: dict, events: Sequence[str], past: Sequence[dict], cfg: dict, n_images_note: str) -> str:
    """Python port of StateDescriber.Describe plus the arena's additions (observable facts only)."""
    lang = cfg.get("lang", "ko")
    add = set(cfg.get("instr", []))
    en = lang == "en"
    v = view
    L: List[str] = []
    stage = int(v.get("stage", 2))
    if en:
        L.append("[Task] Land on a skin of the human and feed without being caught.")
        st = f"[Now] {_f(v['sim_time'])} s / {float(v['episode_seconds']):.0f} s. Human: {'walking' if v['human_walking'] else 'standing'}"
        st += (", ALERT" if v["alert"] else ", calm") if stage >= 2 else ""
        L.append(st + ".")
        if stage >= 2:
            L.append(f"Hand: MOVING, {_f(v['hand_dist'])} m away, approaching at {_f(v['hand_closing'])} m/s." if v["hand_active"]
                     else "Hand: resting.")
        if v.get("hide_stale"):
            L.append(f"[Warning] Hiding here for {_f(v['hide_elapsed'])} s and the human is still alert: this spot seems visible, move to another.")
        L.append(f"Mosquito: landed, feeding {_f(v['feed_progress'])}/{float(v['feed_time']):.0f} s." if v["landed"] else "Mosquito: flying.")
    else:
        L.append("[과제] 사람에게 들키지 않고 피부에 착지해 흡혈하라.")
        st = f"[상황] {_f(v['sim_time'])}초 / {float(v['episode_seconds']):.0f}초. 사람: {'걷는 중' if v['human_walking'] else '서 있음'}"
        st += (", 경계 중" if v["alert"] else ", 평온") if stage >= 2 else ""
        L.append(st + ".")
        if stage >= 2:
            L.append(f"손: 움직이는 중, {_f(v['hand_dist'])}m, 다가오는 속도 {_f(v['hand_closing'])}m/s." if v["hand_active"] else "손: 쉬는 중.")
        if v.get("hide_stale"):
            L.append(f"[주의] 지금 숨은 곳에서 {_f(v['hide_elapsed'])}초가 지났는데도 사람이 경계 중이다. 이곳은 사람 눈에 띄는 것 같으니 다른 후보로 옮겨라.")
        L.append(f"모기: 착지 중, 흡혈 {_f(v['feed_progress'])}/{float(v['feed_time']):.0f}초." if v["landed"] else "모기: 비행 중.")

    if "threat_events" in add and not en:
        # eval/deterministic's threat_events=1 (experiment 24): the line only for the hand and the alert start, same wording
        tv = [t for e, t in (("hand_active", "사람의 손이 움직이기 시작했다."), ("alert_start", "사람이 경계를 시작했다.")) if e in events]
        if tv:
            L.insert(1, "[방금 일어난 일] " + " ".join(tv))
    if "events" in add and events:
        ev = [EVENT_TEXT[lang][e] for e in events if e in EVENT_TEXT[lang]]
        if ev:
            L.insert(1, ("[Just happened] " if en else "[방금 일어난 일] ") + " ".join(ev))

    skins = v.get("skins") or []
    fail = " (failed)" if en else "(착지 실패)"
    name = (lambda s: SKIN_EN.get(s["name"], s["name"])) if en else (lambda s: s["name"])
    L.append(("Skins: " if en else "피부: ") + ", ".join(
        f"{s['id']} {name(s)} {_f(s['dist'])}m" + (fail if s.get("failed") else "") for s in skins))
    if skins:
        n = min(skins, key=lambda s: s["dist"])
        L.append(("Nearest skin: " if en else "가장 가까운 피부: ") + f"{n['id']} {name(n)} {_f(n['dist'])}m" + (fail if n.get("failed") else ""))
    pts = v.get("candidates") or []
    lean = "lean" in add and not v["alert"] and not v.get("hand_active") and "subgoal_timeout" not in events
    if pts and not lean:
        head = ("Points (labelled in the images; from mosquito / from human head / height): " if en
                else "후보 지점(이미지에 번호 표시, 모기로부터 / 사람 머리로부터 / 높이): ")
        here = " (hiding here now)" if en else "(지금 숨은 곳)"
        L.append(head + ", ".join(f"{p['id']} {_f(p['dist'])}m / {_f(p['head_dist'])}m / {_f(p['height'])}m" + (here if p.get("near_hide") else "")
                                  for p in pts))
    cur = v.get("current_command")
    L.append(("Last command: " if en else "직전 지시: ") + _cmd_str(cur))

    if ("progress" in add or "progress_hint" in add) and past:
        last = past[-1]
        d0, d1 = target_dist(last.get("view"), cur), target_dist(v, cur)
        if d0 is not None and d1 is not None and cur and cur.get("target"):
            dt = float(v["sim_time"]) - float(last["view"]["sim_time"])
            if en:
                line = f"Progress of the last command: distance to {cur['target']} {d0:.1f} m -> {d1:.1f} m in {dt:.1f} s."
            else:
                line = f"직전 지시의 진행: {cur['target']}까지 거리 {d0:.1f}m → {d1:.1f}m ({dt:.1f}초 동안)."
            if "progress_hint" in add and dt >= 2.0 and d1 > 0.4 and (d0 - d1) < 0.3 * d0:
                line += (" It barely got closer: the straight way is probably blocked; a MOVE_TO detour or another target may work."
                         if en else " 거의 가까워지지 않았다. 곧장 가는 길이 막힌 것 같으니 MOVE_TO로 돌아가거나 다른 목표를 고른다.")
            L.append(line)
    if "history" in add and past:
        rows = []
        for p in past[-4:]:
            evs = ",".join(p.get("events") or []) or "-"
            rows.append(f"{_f(p['view']['sim_time'])}s [{evs}] -> {_cmd_str(p.get('command'))}")
        L.append(("My earlier commands this episode: " if en else "이번 에피소드의 내 이전 지시: ") + "; ".join(rows))
    if n_images_note:
        L.append(n_images_note)

    L.append("[Output] one of these as JSON:" if en else "[출력] 다음 중 하나를 JSON으로:")
    opts = []
    restrict = "options" in add
    calm = not v["alert"] and not v.get("hand_active")
    np_ = len(pts)
    if not restrict or calm or not np_:
        opts.append('{"subgoal": "APPROACH", "target": "S1~S5' + (' one of them"}' if en else ' 중 하나"}'))
    if np_:
        if not restrict or v["alert"]:
            opts.append('{"subgoal": "HIDE", "target": "P1~P%d%s"}' % (np_, " one of them" if en else " 중 하나"))
        opts.append('{"subgoal": "MOVE_TO", "target": "P1~P%d%s"}' % (np_, " one of them" if en else " 중 하나"))
    if stage >= 2 and (not restrict or v.get("hand_active")):
        opts.append('{"subgoal": "EVADE"}')
    L.extend(opts)
    return "\n".join(L) + "\n"


def system_prompt(cfg: dict, image_desc: str, out_line: str) -> str:
    lang = cfg.get("lang", "ko")
    s = SYS_BASE_EN if lang == "en" else SYS_BASE_KO
    if image_desc:
        s += image_desc + "\n"
    for b in cfg.get("system", []):
        if b.startswith("memory:"):
            path = b.split(":", 1)[1]
            s += ("[What I learned from my own earlier runs]\n" if lang == "en" else "[지난 실험에서 내가 겪은 결과]\n") + \
                Path(path).read_text(encoding="utf-8").strip() + "\n"
        elif b == "fewshot_timeout":
            continue  # appended to fewshot below
        else:
            text = BLOCKS[lang][b]
            if b == "fewshot" and "fewshot_timeout" in cfg.get("system", []):
                text += "\n" + BLOCKS[lang]["fewshot_timeout"]
            s += text + "\n"
    return s + out_line


# --------------------------------------------------------------------------- images
def _red_mask(a):
    return (a[..., 0] > 200) & (a[..., 1] < 90) & (a[..., 2] < 90)


class ImageTool:
    def __init__(self, workdir: str) -> None:
        self.dir = Path(workdir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.n = 0
        self.lock = threading.Lock()

    def _save(self, img) -> str:
        with self.lock:
            self.n += 1
            p = self.dir / f"img{self.n % 64:02d}.png"  # recycled: only the current request needs them
        img.save(p)
        return str(p)

    def prepare(self, paths: Sequence[str], opt: dict) -> Tuple[List[Tuple[str, str]], dict]:
        """-> [(caption, path)], detail. paths = [mosquito, overview0..3]."""
        import numpy as np
        from PIL import Image, ImageDraw

        sel = opt.get("select", "all")
        mosq = paths[0] if paths else None
        overs = list(paths[1:5])
        reds = []
        imgs = {}
        for p in overs:
            im = Image.open(p).convert("RGB")
            imgs[p] = im
            reds.append(int(_red_mask(np.asarray(im)).sum()))
        order = sorted(range(len(overs)), key=lambda i: -reds[i])
        chosen: List[Tuple[str, str]] = []  # (kind, path)
        if sel in ("all", "mosq", "mosq+over_m", "mosq+over2_m") and mosq:
            chosen.append(("mosq", mosq))
        if sel in ("all", "over"):
            chosen += [("over%d" % i, p) for i, p in enumerate(overs)]
        elif sel in ("over_m", "mosq+over_m") and overs:
            chosen.append(("over%d" % order[0], overs[order[0]]))
        elif sel == "mosq+over2_m" and overs:
            chosen += [("over%d" % i, overs[i]) for i in sorted(order[:2])]
        detail = {"images": [k for k, _ in chosen], "red_px": reds}

        def process(kind, p):
            im = imgs.get(p) or Image.open(p).convert("RGB")
            im = im.copy()
            a = np.asarray(im)
            if opt.get("bg") == "grey":
                m = (a[..., 0] > 230) & (a[..., 1] < 30) & (a[..., 2] > 230)  # the magenta of the missing room shader
                a = a.copy()
                a[m] = (150, 150, 150)
                im = Image.fromarray(a)
            if opt.get("ring_m") and kind.startswith("over"):
                ys, xs = np.nonzero(_red_mask(a))
                if len(xs) >= 20:
                    cx, cy = float(np.median(xs)), float(np.median(ys))
                    r = max(14, im.width // 18)
                    d = ImageDraw.Draw(im)
                    for w in range(3):
                        d.ellipse([cx - r - w, cy - r - w, cx + r + w, cy + r + w], outline=(255, 0, 0))
            sc = float(opt.get("scale", 1.0))
            if sc != 1.0:
                im = im.resize((int(im.width * sc), int(im.height * sc)), Image.LANCZOS)
            return im

        out: List[Tuple[str, str]] = []
        need_proc = opt.get("bg") == "grey" or opt.get("ring_m") or float(opt.get("scale", 1.0)) != 1.0
        over_items = [(k, p) for k, p in chosen if k.startswith("over")]
        if opt.get("grid") and len(over_items) == 4:
            tiles = [process(k, p) for k, p in over_items]
            w, h = tiles[0].size
            g = Image.new("RGB", (2 * w, 2 * h))
            for i, t in enumerate(tiles):
                g.paste(t, ((i % 2) * w, (i // 2) * h))
            if int(opt.get("grid_size", 0)):
                gs = int(opt["grid_size"])
                g = g.resize((gs, gs), Image.LANCZOS)
            for k, p in chosen:
                if k == "mosq":
                    out.append(("mosq", self._save(process(k, p)) if need_proc else p))
            out.append(("grid", self._save(g)))
        else:
            for k, p in chosen:
                out.append((k, self._save(process(k, p)) if need_proc else p))
        return out, detail


def image_note(items: List[Tuple[str, str]], lang: str, captions: bool) -> Tuple[str, str]:
    """(system description, instruction note) for the images actually sent."""
    kinds = [k for k, _ in items]
    if not kinds:
        return "", ("No images are given; decide from the text." if lang == "en" else "이미지는 주어지지 않는다. 글로 된 상황만 보고 고른다.")
    parts_ko, parts_en = [], []
    if "mosq" in kinds:
        parts_ko.append("모기 시점 1장")
        parts_en.append("one image from the mosquito's eyes")
    n_over = sum(k.startswith("over") for k in kinds)
    if n_over:
        parts_ko.append(f"방 위쪽 모서리에서 본 전경 {n_over}장")
        parts_en.append(f"{n_over} overview image(s) from upper room corners")
    if "grid" in kinds:
        parts_ko.append("방 네 위쪽 모서리에서 본 전경 4장을 2x2로 붙인 그림 1장")
        parts_en.append("one 2x2 grid of the four overview images from the upper room corners")
    ko = "이미지는 " + ", ".join(parts_ko) + "이다. 피부 ID(S1~S5, 하늘색)와 후보 지점 ID(P1~P8, 노란색)가 표시되어 있고, 전경에는 모기의 현재 위치가 빨간 M으로 표시되어 있다."
    en = "The images are " + ", ".join(parts_en) + ". Skin IDs (S1-S5, cyan) and point IDs (P1-P8, yellow) are drawn; overviews mark the mosquito with a red M."
    return (en if lang == "en" else ko), ""


CAPTION = {
    "ko": {"mosq": "그림: 모기 시점 (모기 눈에 보이는 것)", "grid": "그림: 방 전경 4장 (2x2, 위쪽 모서리에서 내려다봄, 빨간 M = 모기)",
           "over": "그림: 방 전경 (위쪽 모서리 {i}에서 내려다봄, 빨간 M = 모기)"},
    "en": {"mosq": "Image: the mosquito's own view", "grid": "Image: the four room overviews (2x2, from the upper corners, red M = mosquito)",
           "over": "Image: room overview from upper corner {i} (red M = mosquito)"},
}


# --------------------------------------------------------------------------- planner
_JSON_ALL = re.compile(r"\{[^{}]*\}")


class ArenaPlanner:
    name = "arena"

    def __init__(self, backend, cfg: dict, workdir: str) -> None:
        self.b = backend          # TransformersBackend (net + processor) or None for a dry run
        self.cfg = cfg
        self.model = getattr(backend, "model", "none")
        self.log = EpisodeLog()
        self.images = ImageTool(workdir)
        self._history_turns: List[dict] = []

    def memory(self) -> str:
        return self.b.memory() if hasattr(self.b, "memory") else ""

    # ---- model calls
    def _gen(self, system: str, content: List[dict], max_new: int, sample: bool = False, temp: float = 0.7, n: int = 1) -> List[str]:
        torch = self.b.torch
        messages = [{"role": "system", "content": [{"type": "text", "text": system}]}] + self._history_turns +             [{"role": "user", "content": content}]
        inputs = self.b.encode(messages) if hasattr(self.b, "encode") else self.b.processor.apply_chat_template(
            messages, tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors="pt").to(self.b.net.device)
        kw = dict(max_new_tokens=max_new)
        if sample:
            kw.update(do_sample=True, temperature=temp, top_p=0.95, num_return_sequences=n)
        else:
            kw.update(do_sample=False)
        try:
            with torch.inference_mode():
                out = self.b.net.generate(**inputs, **kw)
        except torch.cuda.OutOfMemoryError:
            # two planners share a GPU; free the cache and try once more before failing the request
            torch.cuda.empty_cache()
            print("arena: CUDA out of memory, retrying once", file=sys.stderr, flush=True)
            with torch.inference_mode():
                out = self.b.net.generate(**inputs, **kw)
        new = out[:, inputs["input_ids"].shape[1]:]
        return self.b.processor.batch_decode(new, skip_special_tokens=True)

    @staticmethod
    def _last_json(text: str) -> str:
        found = _JSON_ALL.findall(text or "")
        return found[-1] if found else (text or "")

    # ---- main entry
    def generate(self, instruction: str, images: Sequence[str], use_images: bool, meta: Optional[dict] = None):
        cfg = self.cfg
        if not cfg:  # a0: exactly the original planner
            return self.b.generate(instruction, images, use_images), {}
        lang = cfg.get("lang", "ko")
        m = sanitize_meta(meta)
        view, events, ep = m["view"], m["events"], m["episode"]
        past = self.log.past(ep) if ep else []
        if cfg.get("alfworld") and view is not None and self.b is not None:
            return self._alfworld(view, events, ep, past, cfg, images if use_images else None)

        # which images, if any
        iopt = dict(cfg.get("images", {}))
        when = iopt.get("when", "always")
        alert = bool(view and view.get("alert"))
        hand = bool(view and view.get("hand_active"))
        gate = {"always": True, "alert": alert, "threat": alert or hand, "timeout": "subgoal_timeout" in events,
                "notcalm": alert or hand or "subgoal_timeout" in events}[when]
        items: List[Tuple[str, str]] = []
        detail: dict = {}
        if use_images and images and gate and iopt.get("select", "all") != "none":
            items, detail = self.images.prepare(images, iopt)
        sys_img, note = image_note(items, lang, iopt.get("captions", False))

        # instruction
        if view is not None:
            text = render_instruction(view, events, past, cfg, note)
        else:  # no view (old build): Unity's text
            text = (note + "\n" + instruction) if note else instruction
        if (cfg.get("episode_chat") or {}).get("react") and view is not None:
            text = (f"[Observation {_f(view['sim_time'])} s]\n" if lang == "en" else f"[관찰 {_f(view['sim_time'])}초]\n") + text
        dec = dict(cfg.get("decode", {}))
        mode = dec.get("mode", "greedy")
        out_line = OUT_ONLY[lang]
        if mode == "cot":
            out_line = ("First write 'Thinking:' and two or three short sentences (under 60 words) about the situation, then the JSON line on the last line."
                        if lang == "en" else "먼저 '생각:' 뒤에 상황 판단을 두세 문장(100자 이내)으로 짧게 쓰고, 마지막 줄에 JSON 한 줄을 출력한다.")
        system = system_prompt(cfg, sys_img, out_line)

        content: List[dict] = []
        caps = iopt.get("captions", False)
        # 11/30 (autoregressive): the previous decision's images and the command chosen then, before the current ones.
        prev_opt = cfg.get("prev_images", "none")
        prev = next((p for p in reversed(past) if p.get("images")), None) if prev_opt != "none" and items else None
        if prev is not None:
            caps = True
            pimgs, pcmd = prev["images"], _cmd_str(prev.get("command"))
            pt = _f(prev["view"]["sim_time"])
            sel: List[Tuple[str, str]] = []
            if prev_opt == "all":
                sel = [("mosq", pimgs[0])] + [("over%d" % i, q) for i, q in enumerate(pimgs[1:5])]
            else:
                idx = int(prev.get("over_m", 0))
                if prev_opt == "over_m_mosq":
                    sel.append(("mosq", pimgs[0]))
                sel.append(("over%d" % idx, pimgs[1 + idx]))
                # the same camera now, so the two can be compared directly
                if not any(k == "over%d" % idx for k, _ in items):
                    items = items + [("over%d" % idx, images[1 + idx])]
            content.append({"type": "text", "text": (f"[Before] {pt} s, the command chosen then: {pcmd}. Images from that moment:"
                                                     if lang == "en" else f"[이전 시점] {pt}초, 그때 고른 지시: {pcmd}. 그때의 그림:")})
            for k, q in sel:
                cap = CAPTION[lang]["over"].format(i=k[-1]) if k.startswith("over") else CAPTION[lang][k]
                content.append({"type": "text", "text": cap})
                content.append({"type": "image", "image": q})
            content.append({"type": "text", "text": "[Now] The current images (decide from these):" if lang == "en"
                            else "[지금] 아래가 지금 상황의 그림이다 (이것을 보고 고른다):"})
            detail["prev_images"] = [k for k, _ in sel]
        # 11/30 (episode chat, {I, a}_0..t): every earlier decision of the episode as a user turn (its images and
        # its instruction) and an assistant turn (the command actually chosen), then the current turn.
        self._history_turns = []
        ec = cfg.get("episode_chat")
        if ec and past:
            from PIL import Image
            for e in past[-int(ec.get("max_steps", 8)):]:
                uc: List[dict] = []
                pim = e.get("images")
                if pim and use_images and ec.get("past_images", "compact") != "none":
                    if ec.get("past_images", "compact") == "full":
                        uc += [{"type": "image", "image": q} for q in pim[:5]]
                    else:
                        sz = int(ec.get("past_size", 168))
                        for q in (pim[0], pim[1 + int(e.get("over_m", 0))]):
                            im = Image.open(q).convert("RGB").resize((sz, sz), Image.LANCZOS)
                            uc.append({"type": "image", "image": self.images._save(im)})
                # 12/01 react: the stored text already opens with "[관찰 t초]" (observation -> thought + action chain)
                uc.append({"type": "text", "text": e.get("text") or ""})
                self._history_turns.append({"role": "user", "content": uc})
                ans = json.dumps(e["command"], ensure_ascii=False) if e.get("command") else "{}"
                if ec.get("react") and e.get("raw"):
                    ans = e["raw"].strip()  # its own earlier thought and action, as it wrote them
                self._history_turns.append({"role": "assistant", "content": [{"type": "text", "text": ans}]})
            detail["history_turns"] = len(self._history_turns) // 2
        oi = 0
        for k, p in items:
            if caps:
                if k.startswith("over"):
                    oi += 1
                    content.append({"type": "text", "text": CAPTION[lang]["over"].format(i=k[-1])})
                else:
                    content.append({"type": "text", "text": CAPTION[lang][k]})
            content.append({"type": "image", "image": p})

        raw_all: List[str] = []
        if self.b is None:  # dry run: show the prompt
            final = json.dumps({"subgoal": "EVADE"})
            detail.update(system=system, text=text)
        elif mode == "greedy":
            raw = self._gen(system, content + [{"type": "text", "text": text}], int(dec.get("max_new", 32)))[0]
            final = raw
            raw_all = [raw]
        elif mode == "cot":
            raw = self._gen(system, content + [{"type": "text", "text": text}], int(dec.get("max_new", 256)))[0]
            final = self._last_json(raw.split("</think>")[-1]) or self._last_json(raw)
            raw_all = [raw]
        elif mode == "vote":
            n = int(dec.get("n", 5))
            outs = self._gen(system, content + [{"type": "text", "text": text}], int(dec.get("max_new", 32)),
                             sample=True, temp=float(dec.get("temp", 0.7)), n=n)
            greedy = self._gen(system, content + [{"type": "text", "text": text}], int(dec.get("max_new", 32)))[0]
            outs = [greedy] + outs
            votes = Counter()
            first = {}
            for o in outs:
                c = self._parse(o, view)
                if c:
                    key = json.dumps(c, sort_keys=True)
                    votes[key] += 1
                    first.setdefault(key, len(first))
            if votes:
                best = max(votes, key=lambda k: (votes[k], -first[k]))
                final = best
            else:
                final = greedy
            raw_all = outs
            detail["votes"] = dict(votes)
        elif mode in ("describe", "describe_text"):
            q = ("Describe briefly (at most 4 sentences): where the mosquito M is relative to the human and the furniture, "
                 "which furniture lies between M and the human's skins, and which P points are behind furniture as seen from the human's head."
                 if lang == "en" else
                 "그림을 보고 짧게(4문장 이하) 설명하라: 모기 M이 사람과 가구에 대해 어디 있는지, M과 사람 피부 사이에 어떤 가구가 있는지, "
                 "사람 머리에서 볼 때 가구 뒤에 있는 P 지점이 어느 것인지.")
            if items:
                desc = self._gen("You are a careful visual observer." if lang == "en" else "너는 그림을 꼼꼼히 보는 관찰자다.",
                                 content + [{"type": "text", "text": q}], int(dec.get("max_desc", 160)))[0]
            else:
                desc = ""
            detail["desc"] = desc
            extra = (("[What the images show] " if lang == "en" else "[그림 관찰] ") + desc.strip() + "\n") if desc else ""
            final_content = (content if mode == "describe" else []) + [{"type": "text", "text": extra + text}]
            raw = self._gen(system, final_content, int(dec.get("max_new", 32)))[0]
            final = raw
            raw_all = [raw]
        else:
            raise ValueError(f"unknown decode mode {mode}")

        cmd = self._parse(final, view)
        if cmd is None and cfg.get("lenient"):
            # 12/01 (transfer study): read a plain-text command ("APPROACH S1", "EVADE") as well; logged as lenient so
            # strict answer-format compliance can still be reported
            src = (raw_all[-1] if raw_all else final) or ""
            mm = []
            # JSON with a decorated target ("S1 머리", "P3 (low)") or other keys around it
            for js in _JSON_ALL.findall(src):
                sgm = re.search(r"\b(APPROACH|HIDE|MOVE_TO|EVADE)\b", js)
                tgm = re.search(r"\"target\"\s*:\s*\"\s*([SP]\d)", js)
                if sgm:
                    mm.append((sgm.group(1), tgm.group(1) if tgm else ""))
            # plain text ("APPROACH S1", "HIDE(P3)", "EVADE")
            if not mm:
                mm = re.findall(r"\b(APPROACH|HIDE|MOVE_TO|EVADE)\b(?:\s*[(:]?\s*([SP]\d))?", src)
            if mm:
                sg, tg = mm[-1]
                cmd = self._parse(json.dumps({"subgoal": sg, **({"target": tg} if tg else {})}), view)
                if cmd is not None:
                    detail["lenient"] = True
                    final = json.dumps(cmd)
        if cmd is None and cfg.get("fallback") == "nearest" and view and view.get("skins"):
            skins = [s for s in view["skins"] if not s.get("failed")] or view["skins"]
            cmd = {"subgoal": "APPROACH", "target": min(skins, key=lambda s: s["dist"])["id"]}
            detail["fallback"] = True
            final = json.dumps(cmd)
        if ep and view is not None:
            reds = detail.get("red_px") or []
            self.log.add(ep, {"view": view, "events": events, "command": cmd,
                              "images": list(images) if use_images and len(images) >= 5 else None,
                              "over_m": max(range(len(reds)), key=lambda i: reds[i]) if reds else 0,
                              "text": text, "raw": (raw_all[-1] if raw_all else final)})
        self._history_turns = []
        if raw_all and mode != "greedy":
            detail["raw"] = raw_all[:6]
        if self.b is not None:
            detail.pop("system", None)
        detail["prompt"] = text  # what the model read (the logged instruction is Unity's)
        return final, detail

    # ---- ALFWorld-style loop (12/01): the verl-agent / G-Skill ALFWorld prompt, with this world's observation written
    # the way ALFWorld writes its own (sentences), admissible actions as text commands, <thought>/<action> tags and
    # the last few [Observation k, Action k] pairs. Only masked-view facts and events go into the observation.
    ALF_TEMPLATE = (
        "\nYou are an expert agent operating in the {env} Environment. Your task is to: {task}\n\n"
        "{skills}"
        "Prior to this step, you have already taken {step_count} step(s). Below are the most recent {history_length} "
        "observations and the corresponding actions you took: {action_history}\n\n"
        "You are now at step {current_step} and your current observation is: {obs}\n\n"
        "Your admissible actions of the current situation are: [{admissible}].\n\n"
        "Now it's your turn to take an action.\n\n"
        "You should first reason step-by-step about the current situation. This reasoning process MUST be enclosed within "
        "<thought> </thought> tags.\n\n"
        "Once you've finished your reasoning, you should choose an admissible action for current step and present it within "
        "<action> </action> tags.\n\n")
    ALF_TEMPLATE_NO_HIS = (
        "\nYou are an expert agent operating in the {env} Environment. Your task is to: {task}\n\n"
        "{skills}"
        "Your current observation is: {obs}\n\n"
        "Your admissible actions of the current situation are: [{admissible}].\n\n"
        "Now it's your turn to take an action.\n\n"
        "You should first reason step-by-step about the current situation. This reasoning process MUST be enclosed within "
        "<thought> </thought> tags.\n\n"
        "Once you've finished your reasoning, you should choose an admissible action for current step and present it within "
        "<action> </action> tags.\n\n")
    ALF_EVENTS = {"episode_start": "A new episode started.", "alert_start": "The human heard or saw you and became alert.",
                  "alert_end": "The human calmed down.", "hand_active": "The human's hand started moving.",
                  "subgoal_achieved": "Your last action was completed.",
                  "subgoal_timeout": "Your last action did not finish within 8 seconds (you did not get there).",
                  "hide_stale": "You have been hiding for a while and the human is still alert."}

    @staticmethod
    def _alf_obs(v: dict, events) -> str:
        sk_en = lambda s: SKIN_EN.get(s["name"], s["name"])
        parts = [" ".join(ArenaPlanner.ALF_EVENTS[e] for e in events if e in ArenaPlanner.ALF_EVENTS)]
        parts.append(f"Time is {float(v['sim_time']):.1f} of {float(v['episode_seconds']):.0f} seconds.")
        parts.append(f"The human is {'walking' if v['human_walking'] else 'standing'} and {'ALERT' if v['alert'] else 'calm'}.")
        parts.append(f"The human's hand is moving, {float(v['hand_dist']):.1f} m from you." if v.get("hand_active") else "The human's hand is resting.")
        parts.append(f"You are on the skin, feeding ({float(v['feed_progress']):.1f} of {float(v['feed_time']):.0f} s)." if v.get("landed")
                     else "You are flying.")
        parts.append("Looking around, you see skin " + ", skin ".join(
            f"{s['id']} ({sk_en(s)}, {float(s['dist']):.1f} m away{', failed before' if s.get('failed') else ''})" for s in v["skins"]) + ".")
        if v.get("candidates"):
            parts.append("You also see point " + ", point ".join(
                f"{p['id']} ({float(p['dist']):.1f} m away, {float(p['head_dist']):.1f} m from the human's head, "
                f"{float(p['height']):.1f} m high{', where you are hiding' if p.get('near_hide') else ''})" for p in v["candidates"]) + ".")
        return " ".join(x for x in parts if x)

    @staticmethod
    def _alf_actions(v: dict) -> List[str]:
        acts = [f"approach {s['id']}" for s in v["skins"]]
        for p in v.get("candidates") or []:
            acts += [f"hide at {p['id']}", f"go to {p['id']}"]
        if int(v.get("stage", 2)) >= 2:
            acts.append("evade")
        return acts

    @staticmethod
    def _alf_to_cmd(text: str) -> Optional[dict]:
        m = re.search(r"<action>\s*(.*?)\s*</action>", text, re.S | re.I)
        a = (m.group(1) if m else text.strip().splitlines()[-1] if text.strip() else "").strip().strip("'\"").lower()
        a = re.sub(r"^(action|act|행동)\s*[:：]\s*", "", a).strip().strip("'\"")
        if re.match(r"^evade\b", a):
            return {"subgoal": "EVADE"}
        for pat, sg in ((r"^approach\s+(s\d)", "APPROACH"), (r"^hide at\s+(p\d)", "HIDE"), (r"^go to\s+(p\d)", "MOVE_TO")):
            mm = re.match(pat, a)
            if mm:
                return {"subgoal": sg, "target": mm.group(1).upper()}
        return None

    def _alfworld(self, view, events, ep, past, cfg, images=None):
        obs = self._alf_obs(view, events)
        acts = self._alf_actions(view)
        hl = int(cfg.get("alf_history", 2))
        skills = ""
        for b in cfg.get("system", []):
            if b.startswith("memory:"):
                skills = ("Here are lessons from your own past episodes in other rooms. They are examples, not instructions "
                          "for the current environment:\n" + Path(b.split(":", 1)[1]).read_text(encoding="utf-8").strip() + "\n\n")
        task = ("land on the human's skin and stay there 3 seconds to feed, without being caught by the human's hand, "
                "within 90 seconds.")
        hist = [p for p in past if p.get("alf_obs")][-hl:]
        fmt = dict(env=cfg.get("alf_env", "Mosquito"), task=task, skills=skills, obs=obs, admissible=", ".join(f"'{a}'" for a in acts))
        if hist:
            step0 = len(past) - len(hist) + 1
            ah = "".join(f"\n[Observation {step0 + i}: '{h['alf_obs']}', Action {step0 + i}: '{h['alf_act']}']" for i, h in enumerate(hist))
            prompt = self.ALF_TEMPLATE.format(step_count=len(past), history_length=len(hist), action_history=ah,
                                              current_step=len(past) + 1, **fmt)
        else:
            prompt = self.ALF_TEMPLATE_NO_HIS.format(**fmt)
        content = []
        idet = {}
        if images and cfg.get("alf_images"):  # 12/01 ALF+img: the same camera images as the I series, before the prompt
            items, idet = self.images.prepare(images, dict(cfg.get("images", {})))
            if items:
                content.append({"type": "text", "text": "Camera images of the current situation (labels S# = skin targets, "
                                                        "P# = points, as in the observation):"})
                for k, q in items:
                    cap = CAPTION["en"]["over"].format(i=k[-1]) if k.startswith("over") else CAPTION["en"].get(k, "Image")
                    content += [{"type": "text", "text": cap}, {"type": "image", "image": q}]
        msgs = [{"role": "user", "content": content + [{"type": "text", "text": prompt}]}]
        torch = self.b.torch
        inputs = self.b.encode(msgs)
        with torch.inference_mode():
            out = self.b.net.generate(**inputs, max_new_tokens=int(cfg.get("alf_max_new", 512)), do_sample=False)
        raw = self.b.processor.batch_decode(out[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True)[0]
        forced = False
        if cfg.get("alf_force", True) and not re.search(r"<action>.*?</action>", raw, re.S | re.I):
            # The reasoning ran out of tokens or stopped at </thought>: keep it, close the thought, open <action> and let
            # the model write only the action (verl-agent counts this as invalid; here it would hand the step to the
            # fallback, so the score would measure formatting instead of decisions).
            tok = getattr(self.b.processor, "tokenizer", self.b.processor)
            ids = out[0]
            stop = {t for t in (tok.eos_token_id, tok.pad_token_id) if t is not None}
            n = ids.shape[0]
            while n > inputs["input_ids"].shape[1] and int(ids[n - 1]) in stop:
                n -= 1
            body = raw.split("<action>")[0].rstrip()
            closing = "\n" if "</thought>" in body else "\n</thought>\n"
            if "<action>" in raw:  # an unclosed <action>: regenerate from the prompt + body
                n = inputs["input_ids"].shape[1]
                head = tok.encode(body + closing + "<action>", add_special_tokens=False)
            else:
                head = tok.encode(closing + "<action>", add_special_tokens=False)
            suf = torch.tensor(head, dtype=ids.dtype, device=ids.device)
            ids2 = torch.cat([ids[:n], suf]).unsqueeze(0)
            with torch.inference_mode():
                out2 = self.b.net.generate(input_ids=ids2, attention_mask=torch.ones_like(ids2), max_new_tokens=16,
                                           do_sample=False)
            tail = self.b.processor.batch_decode(out2[:, ids2.shape[1]:], skip_special_tokens=True)[0]
            tail = tail.split("</action>")[0].strip().splitlines()[0] if tail.strip() else ""
            raw = body + closing + "<action>" + tail + "</action>"
            forced = True
        cmd = self._alf_to_cmd(raw.split("</think>")[-1])
        if cmd is not None:
            cmd = self._parse(json.dumps(cmd), view)
        act = (re.search(r"<action>\s*(.*?)\s*</action>", raw, re.S | re.I) or [None, raw.strip()[-60:]])[1]
        if ep:
            self.log.add(ep, {"view": view, "events": events, "command": cmd, "images": None, "over_m": 0,
                              "text": obs, "raw": raw, "alf_obs": obs, "alf_act": act, "alf_forced": forced})
        detail = {"prompt": prompt, "raw": [raw], "alf_forced": forced, "alf_images": [k for k in idet.get("images", [])] if isinstance(idet, dict) else None}
        return (json.dumps(cmd) if cmd else raw), detail

    @staticmethod
    def _parse(text: str, view: Optional[dict]) -> Optional[dict]:
        kw = {}
        if view:
            kw["offered_points"] = [p["id"] for p in view.get("candidates") or []]
            if view.get("skins"):
                kw["offered_skins"] = [s["id"] for s in view["skins"]]
        c = parse_planner_output(text, **kw)
        if c is None:
            return None
        return {"subgoal": c.subgoal.name, **({"target": c.target} if c.target else {})}


def load_cfg(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def make_workdir(cfg_path: str) -> str:
    return str(Path(cfg_path).resolve().parent / "planner_tmp") if cfg_path else tempfile.mkdtemp()

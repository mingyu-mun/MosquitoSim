import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "planner_server"))
from playbook import Playbook, gate, parse_json  # noqa: E402


def test_add_render_similar_and_roundtrip(tmp_path):
    pb = Playbook()
    a = pb.add("strategies", "상황: 시작 직후 사람이 평온할 때 → 행동: 뒤쪽 후보로 MOVE_TO", "r00e0000")
    b = pb.add("pitfalls", "같은 자리 근처 HIDE가 두 번 시간 초과되면 그 근처는 버린다", "r05e0000")
    assert (a.id, b.id) == ("str-001", "pit-001")
    assert pb.similar("상황: 시작 직후 사람이 평온할 때 → 행동: 뒤쪽 후보로 MOVE_TO 한다") is a
    assert pb.similar("손이 움직이면 EVADE") is None
    a.helpful, b.harmful = 2, 3
    assert "[str-001] helpful=2 harmful=0 ::" in pb.render()
    assert "helpful" not in pb.render(counters=False)
    assert "pit-001" not in pb.render(top=1)
    pb.save(tmp_path / "p.json")
    back = Playbook.load(tmp_path / "p.json")
    assert back.render() == pb.render() and back.next_id == {"str": 2, "pit": 2}


def test_gate_and_json():
    assert gate({"trapped": "True"})
    assert gate({"trapped": "False", "hide_spots": "3", "hide_arrived": "0"})
    assert gate({"trapped": "False", "hide_spots": "3", "hide_arrived": "1"}) is None
    assert parse_json('설명 {"a": 1} 끝') == {"a": 1}
    assert parse_json("no json") is None


def test_rule_parsing_and_action_key():
    from playbook import action_key, clean_content, split_rule
    assert clean_content("str-008: helpful=0 harmful=0 :: 상황: A 시 → 행동: HIDE") == "상황: A 시 → 행동: HIDE"
    assert split_rule("상황: 손 움직임 발생 시 → 행동: 즉시 EVADE") == ("손 움직임 발생 시", "즉시 EVADE")
    assert split_rule("손 움직임 발생 시 즉시 EVADE를 수행해야 함.")[0] == "손 움직임 발생 시"
    assert action_key("EVADE 하지 않고, APPROACH를 조정해야 함.") == "APPROACH"
    assert action_key("즉시 APPROACH를 중단하고 HIDE 또는 MOVE_TO로 위치 재조정") == "HIDE"
    assert action_key("숨기기 대신 다음 피부 지점으로 APPROACH") == "APPROACH"
    assert action_key("즉시 EVADE를 수행하지 않도록 유지해야 함.") is None      # landing is not a planner choice
    assert action_key("추가적인 APPROACH는 필요 없음.") is None


def test_situation_keys_meet_across_wordings():
    from playbook import match_situation, situation_key
    assert situation_key("손 움직임 발생 시") == "손 움직임"
    assert situation_key("손 움직임이 없을 때") == "손 쉼"
    assert situation_key("경계 시작 시") == "경계 시작"                         # not '에피소드 시작'
    assert situation_key("에피소드 시작, 평온") == "에피소드 시작 + 평온"
    assert situation_key("APPROACH S3 지시 시간 초과 시") == situation_key("피부 접근 시도 후 착지 실패 시")
    assert situation_key("APPROACH S3 지시 시간 초과 시") != situation_key("HIDE P2 지시 시간 초과 시")
    known = {"손 움직임": {}}
    assert match_situation("경계 중 손 움직임 발생 시", known) == "손 움직임"      # narrower counts toward broader
    assert match_situation("손 움직임이 없을 때", known) is None
    two = {"지시 시간 초과 + 접근 지시 + 평온": {}, "지시 시간 초과 + 접근 지시 + 경계 중": {}}
    assert match_situation("접근 지시 시간 초과 시", two) is None                # ambiguous: stays its own situation


def test_format_problem():
    from playbook import format_problem
    ok = "상황: 경계 시작, 비행 중 → 행동: HIDE 높은 곳, 머리에서 먼 편"
    assert format_problem("strategies", ok) is None
    assert "번호" in format_problem("strategies", "상황: 경계 시작 → 행동: HIDE P3")
    assert "숫자" in format_problem("strategies", "상황: 경계 시작 → 행동: 1.5m 떨어진 곳으로 HIDE")
    assert "정해진 말" in format_problem("strategies", "상황: 방이 넓을 때 → 행동: HIDE 높은 곳")
    assert "행동" in format_problem("strategies", "상황: 착지 중 → 행동: 흡혈을 계속한다")
    assert format_problem("env_facts", "지시는 8초 안에 못 가면 시간 초과된다") is None
    assert format_problem("pitfalls", "P3 근처에 숨지 마라")


def test_conflicting_actions_are_held_and_decided_by_share():
    from playbook import resolve
    pb = Playbook()
    pb.evidence = {"손 움직임": {"EVADE": {"content": "상황: 손 움직임 발생 시 → 행동: EVADE", "episodes": ["a", "b"]},
                                 "APPROACH": {"content": "상황: 손 움직임 발생 시 → 행동: APPROACH", "episodes": ["c"]}},
                   "에피소드 시작": {"HIDE": {"content": "상황: 에피소드 시작 → 행동: HIDE", "episodes": ["d", "e", "f"]},
                                "APPROACH": {"content": "상황: 에피소드 시작 → 행동: APPROACH", "episodes": ["g"]}}}
    log = []
    resolve(pb, ["손 움직임", "에피소드 시작"], 0.7, log)
    assert "보류" in log[0] and pb.strategy_for("손 움직임") is None          # 67% < 70%
    b = pb.strategy_for("에피소드 시작")
    assert b and b.action == "HIDE" and b.source == "d"                       # 75%
    # the Validator removes it: HIDE no longer counts, APPROACH is now the only live action
    pb.pruned["에피소드 시작"] = ["HIDE"]
    pb.bullets.remove(b)
    resolve(pb, ["에피소드 시작"], 0.7, log)
    assert pb.strategy_for("에피소드 시작").action == "APPROACH"


def test_situation_verdict_overrides_episode_proposals():
    from playbook import resolve
    pb = Playbook()
    pb.evidence = {"손 움직임": {"APPROACH": {"content": "상황: 손 움직임 → 행동: APPROACH", "episodes": list("abcd")}}}
    pb.verdicts = {"손 움직임": {"action": "EVADE", "rule": "상황: 손 움직임 → 행동: EVADE", "round": 1,
                               "decisions": 30, "confidence": "medium", "comparison": ""}}
    log = []
    resolve(pb, ["손 움직임"], 0.6, log)
    assert pb.strategy_for("손 움직임").action == "EVADE" and pb.strategy_for("손 움직임").source == "상황 단위"
    pb.pruned["손 움직임"] = ["EVADE"]
    pb.bullets.clear()
    resolve(pb, ["손 움직임"], 0.6, log)                                       # a pruned verdict falls back
    assert pb.strategy_for("손 움직임").action == "APPROACH"


def test_situations_from_decision_records():
    import situations as S
    instr = ("[상황] 1.6초 / 90초. 사람: 서 있음, 경계 중.\n손: 움직이는 중, 0.6m, 다가오는 속도 -0.1m/s.\n모기: 비행 중.\n"
             "피부: S1 머리 0.9m, S2 왼팔 1.0m(착지 실패), S3 오른쪽 종아리 0.8m\n"
             "후보 지점(이미지에 번호 표시, 모기로부터 / 사람 머리로부터 / 높이): P1 3.0m / 3.1m / 0.5m, "
             "P2 2.0m / 1.9m / 2.0m(지금 숨은 곳), P3 1.6m / 1.3m / 2.0m\n직전 지시: HIDE P2\n")
    v = S.view_of(instr)
    assert v.alert is True and v.hand and not v.landed and len(v.skins) == 3 and len(v.cands) == 3
    assert v.skins[2][1] == "오른쪽 종아리"
    d = {"events": ["hand_active"], "current_command": {"subgoal": "HIDE", "target": "P2"}, "instruction": instr}
    assert S.canonical(S.situation_tags(d, v)) == "손 움직임"
    d2 = dict(d, events=["subgoal_timeout"])
    assert S.canonical(S.situation_tags(d2, v)) == "지시 시간 초과 + 숨기 지시 + 경계 중"
    assert S.describe_action({"subgoal": "APPROACH", "target": "S3"}, v) == "APPROACH(오른쪽 종아리, 가장 가까운 피부)"
    assert S.describe_action({"subgoal": "HIDE", "target": "P1"}, v) == "HIDE(낮은 곳, 머리에서 먼 편, 모기에서 먼 편)"
    assert "지금 숨은 곳" in S.describe_action({"subgoal": "HIDE", "target": "P2"}, v)
    # the logged privileged candidate flags are never needed: only the instruction is read

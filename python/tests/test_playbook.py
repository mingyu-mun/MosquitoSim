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
    assert situation_key("APPROACH S3 지시 시간 초과 시") == situation_key("피부 접근 시도 후 착지 실패 시")
    assert situation_key("APPROACH S3 지시 시간 초과 시") != situation_key("HIDE P2 지시 시간 초과 시")
    known = {"손 움직임": {}}
    assert match_situation("경계 중 손 움직임 발생 시", known) == "손 움직임"      # narrower counts toward broader
    assert match_situation("손 움직임이 없을 때", known) is None


def test_conflicting_actions_are_held_and_decided_by_share():
    from playbook import resolve
    pb = Playbook()
    pb.evidence = {"손 움직임": {"EVADE": {"content": "상황: 손 움직임 발생 시 → 행동: EVADE", "episodes": ["a", "b"]},
                                 "APPROACH": {"content": "상황: 손 움직임 발생 시 → 행동: APPROACH", "episodes": ["c"]}},
                   "에피소드 시작": {"HIDE": {"content": "상황: 시작 시 → 행동: HIDE", "episodes": ["d", "e", "f"]},
                                "APPROACH": {"content": "상황: 시작 시 → 행동: APPROACH", "episodes": ["g"]}}}
    log = []
    resolve(pb, ["손 움직임", "에피소드 시작"], 0.7, log)
    assert "보류" in log[0] and pb.strategy_for("손 움직임") is None          # 67% < 70%
    b = pb.strategy_for("에피소드 시작")
    assert b and b.action == "HIDE" and b.source == "d"                       # 75%
    # the Validator removes it: HIDE no longer counts, APPROACH is now the only live action
    pb.evidence["에피소드 시작"]["HIDE"]["pruned"] = True
    pb.bullets.remove(b)
    resolve(pb, ["에피소드 시작"], 0.7, log)
    assert pb.strategy_for("에피소드 시작").action == "APPROACH"

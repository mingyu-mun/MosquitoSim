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

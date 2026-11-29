import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "planner_server"))
import rules  # noqa: E402
import situations as S  # noqa: E402

INSTR = ("[상황] 1.6초 / 90초. 사람: 서 있음, 경계 중.\n손: 움직이는 중, 0.6m, 다가오는 속도 -0.1m/s.\n모기: 비행 중.\n"
         "피부: S1 머리 0.9m, S2 왼팔 1.0m(착지 실패), S3 오른쪽 종아리 0.8m\n"
         "후보 지점(이미지에 번호 표시, 모기로부터 / 사람 머리로부터 / 높이): P1 3.0m / 3.1m / 0.5m, "
         "P2 2.0m / 1.9m / 2.0m(지금 숨은 곳), P3 1.6m / 1.3m / 2.0m\n직전 지시: HIDE P2\n")


def make_run(path: Path, results, images=False):
    """results: list of (success, caught, timeout) per episode; one decision each."""
    path.mkdir(parents=True)
    imgs = {}
    for i in range(len(results)):
        names = ["d000_mosquito.png"] + [f"d000_overview{j}.png" for j in range(4)]
        imgs[i] = [str(path / "images" / f"e{i}" / n) for n in names]
        if images:
            for p in imgs[i]:
                Path(p).parent.mkdir(parents=True, exist_ok=True)
                Path(p).write_bytes(b"png")
    head = "episode,room,success,caught,trapped,timeout,sim_time,start_key\n"
    rows = [f"val/s1/r{i:02d}e0000,{i},{s},{c},False,{t},{10 + i},k{i}\n" for i, (s, c, t) in enumerate(results)]
    (path / "episodes.csv").write_text(head + "".join(rows), encoding="utf-8")
    with open(path / "decisions.jsonl", "w", encoding="utf-8") as fh:
        for i in range(len(results)):
            fh.write(json.dumps({"episode": f"val/s1/r{i:02d}e0000", "decision": 0, "sim_time": 0.0,
                                 "events": ["alert_start"], "instruction": INSTR, "images": imgs[i],
                                 "command": {"subgoal": "HIDE", "target": "P3"}}, ensure_ascii=False) + "\n")


def test_rule_format():
    ok = "상황: 경계 시작, 비행 중 → 행동: HIDE 높은 곳, 머리에서 먼 편"
    assert rules.problem(ok) is None
    assert "번호" in rules.problem("상황: 경계 시작 → 행동: HIDE P3")
    assert "숫자" in rules.problem("상황: 지시 시간 초과가 2번 → 행동: MOVE_TO 다른 곳")
    assert "형식" in rules.problem("경계가 시작되면 숨어라 HIDE")
    assert "행동" in rules.problem("상황: 착지 중 → 행동: 흡혈을 계속한다")


def test_record_score_paired_and_prompt(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    make_run(a, [("True", "False", "False"), ("False", "True", "False"), ("False", "False", "True")])
    make_run(b, [("True", "False", "False"), ("True", "False", "False"), ("False", "True", "False")])
    h = tmp_path / "h.json"
    (tmp_path / "r.txt").write_text("- 상황: 경계 시작 → 행동: HIDE 높은 곳\n", encoding="utf-8")
    for run, rf, note in ((a, None, "none"), (b, str(tmp_path / "r.txt"), "x")):
        rules.cmd_record(SimpleNamespace(history=str(h), run=str(run), rules=rf, note=note))
    hist = rules.load_history(h)
    assert [x["score"]["success"] for x in hist["attempts"]] == [1, 2]
    assert hist["attempts"][1]["rules"] == ["상황: 경계 시작 → 행동: HIDE 높은 곳"]
    assert hist["attempts"][1]["vs_best"]["gained"] == 1 and hist["attempts"][1]["vs_best"]["lost"] == 0
    parts, meta = rules.build_prompt(hist)
    prompt = rules.as_text(parts)
    assert meta["images"] == []                         # no image files in this run
    assert meta["best"] == "a1" and meta["reference"] == "a0"
    assert "시도 a0 (규칙 없음)" in prompt and "[상황별 행동 변화: a0 → a1]" in prompt
    tables = prompt.split("[가장 최근 시도")[1].split("[쓰는 법]")[0]
    assert "HIDE(높은 곳" in tables and "P3" not in tables and "S2" not in tables
    # the same list again is flagged; a fresh one is not
    good, bad = rules.check({"rules": ["상황: 경계 시작 → 행동: HIDE 높은 곳"]}, hist, 5)
    assert any("똑같은" in x for x in bad)
    good, bad = rules.check({"rules": ["상황: 경계 시작 → 행동: HIDE 머리에서 먼 편", "상황: P1 → 행동: HIDE"]}, hist, 5)
    assert good == ["상황: 경계 시작 → 행동: HIDE 머리에서 먼 편"] and len(bad) == 1


def test_write_with_a_fake_model(tmp_path, monkeypatch):
    a = tmp_path / "a"
    make_run(a, [("False", "True", "False")] * 3)
    h = tmp_path / "h.json"
    rules.cmd_record(SimpleNamespace(history=str(h), run=str(a), rules=None, note="none"))
    answers = iter(['{"analysis": "x", "rules": ["상황: 경계 시작 → 행동: HIDE P2"]}',
                    '{"analysis": "y", "rules": ["상황: 경계 시작 → 행동: HIDE 높은 곳, 지금 숨은 곳이 아닌 곳"]}'])
    import runs
    monkeypatch.setattr(runs, "Writer", lambda model: (lambda system, user, n: next(answers)))
    out = tmp_path / "out"
    assert rules.cmd_write(SimpleNamespace(history=str(h), model="x", out=str(out), max_rules=5,
                                           max_new_tokens=100, tries=3, no_images=False)) == 0
    assert (out / "rules.txt").read_text(encoding="utf-8").strip() == "- 상황: 경계 시작 → 행동: HIDE 높은 곳, 지금 숨은 곳이 아닌 곳"
    log = json.loads((out / "answer.json").read_text(encoding="utf-8"))
    assert len(log["tries"]) == 2 and log["tries"][0]["problems"]


def test_situations_from_decision_records():
    v = S.view_of(INSTR)
    assert v.alert is True and v.hand and not v.landed and len(v.skins) == 3 and len(v.cands) == 3
    d = {"events": ["subgoal_timeout"], "current_command": {"subgoal": "HIDE", "target": "P2"}, "instruction": INSTR}
    assert S.canonical(S.situation_tags(d, v)) == "지시 시간 초과 + 숨기 지시 + 경계 중"
    assert S.describe_action({"subgoal": "APPROACH", "target": "S3"}, v) == "APPROACH(오른쪽 종아리, 가장 가까운 피부)"
    assert S.describe_action({"subgoal": "HIDE", "target": "P1"}, v) == "HIDE(낮은 곳, 머리에서 먼 편, 모기에서 먼 편)"


def test_prompt_shows_images_of_a_good_and_a_bad_decision(tmp_path):
    a = tmp_path / "a"
    make_run(a, [("True", "False", "False"), ("False", "True", "False"), ("False", "False", "True")], images=True)
    h = tmp_path / "h.json"
    rules.cmd_record(SimpleNamespace(history=str(h), run=str(a), rules=None, note="none"))
    parts, meta = rules.build_prompt(rules.load_history(h))
    imgs = [p["image"] for p in parts if isinstance(p, dict)]
    assert [x["tag"] for x in meta["images"]] == ["좋게 끝남", "나쁘게 끝남"]
    assert len(imgs) == 4 and all(Path(p).stem in ("d000_overview0", "d000_overview2") for p in imgs)
    text = rules.as_text(parts)
    assert "[예시 이미지]" in text and text.index("[예시 이미지]") < text.index("[쓰는 법]")
    parts, meta = rules.build_prompt(rules.load_history(h), images=False)
    assert not [p for p in parts if isinstance(p, dict)] and "[예시 이미지]" not in rules.as_text(parts)


def test_memory_shows_other_rooms_by_situation(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "planner_server"))
    from memory import Memory, entries_of
    a = tmp_path / "cmp" / "eval" / "vlm__x"
    make_run(a, [("True", "False", "False"), ("False", "True", "False"), ("True", "False", "False")])
    m = Memory(entries_of(a))
    ctx = {"events": ["alert_start"], "room": 0, "current_command": {"subgoal": "HIDE", "target": "P2"}}
    text, shown = m.retrieve(INSTR, ctx)
    assert shown["situation"] == "경계 시작" and "r00e0000" not in json.dumps(shown)   # its own room is left out
    assert shown["good"][0]["n"] == 1 and shown["good"][0]["tried"] == 2              # rooms 1 and 2 remain
    assert "P3" not in text and "HIDE(높은 곳)" in text
    text, shown = m.retrieve(INSTR, {"events": ["hand_active"], "room": 5})
    assert shown.get("used") == "손 움직임" or text == ""

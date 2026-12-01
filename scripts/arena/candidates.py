#!/usr/bin/env python3
"""Arena candidates (11/30). Writes a jobs file for arena_run.py.

    python3 scripts/arena/candidates.py --round 1 --seed 1 > jobs_r1.json
    python3 scripts/arena/candidates.py --names T03,I05 --seeds 2,3 > jobs_r2.json

Every candidate starts from the plain VLM (a0: no rules, no memory) and changes only how the planner is asked
(text, images, decoding). None reads oracle-only information: arena.py sees the masked view and the events only.
Text-only candidates run as vlm_noimg (no images, faster); image candidates as vlm.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HOME = Path.home()
M8B = str(HOME / "arena/models/Qwen3-VL-8B-Instruct")
M4T = str(HOME / "arena/models/Qwen3-VL-4B-Thinking")

E = ["events"]
C = {}


def add(name, cfg, cond="vlm", desc="", **job):
    C[name] = {"name": name, "cfg": cfg, "condition": cond, "desc": desc, **job}


# --- references without a model (cheap): random skin, nearest skin, masked rule, oracle rule (upper reference)
for r in ("fixed", "nearest", "rule_masked", "rule_oracle"):
    add(f"R_{r}", {}, r, "reference planner", ref=True)
# --- references: the unchanged planner
add("T00_a0", {}, "vlm", "a0: Unity instruction + 5 images, greedy")
add("T01_a0_noimg", {}, "vlm_noimg", "a0 without images")
# --- text (no images)
T = "vlm_noimg"
add("T02_render", {"lang": "ko"}, T, "instruction re-rendered in Python (sanity: same facts as T01)")
add("T03_events", {"instr": E}, T, "[방금 일어난 일] line from the trigger events")
add("T04_rules", {"system": ["rules"]}, T, "decision rules in the system prompt")
add("T05_goal", {"system": ["goal"]}, T, "goal / failure explanation")
add("T06_ev_rules", {"instr": E, "system": ["rules"]}, T)
add("T07_ev_goal", {"instr": E, "system": ["goal"]}, T)
add("T08_progress", {"instr": ["progress"]}, T, "distance to the current target then vs now")
add("T09_prog_hint", {"instr": ["progress_hint"]}, T, "progress + 'probably blocked' hint when it barely got closer")
add("T10_history", {"instr": ["history"]}, T, "last 4 own commands of the episode")
add("T11_ev_prog", {"instr": E + ["progress_hint"]}, T)
add("T12_ev_hist_prog", {"instr": E + ["history", "progress_hint"]}, T)
add("T13_options", {"instr": ["options"]}, T, "only situation-relevant commands offered")
add("T14_ev_options", {"instr": E + ["options"]}, T)
add("T15_ev_lean", {"instr": E + ["lean"]}, T, "point list hidden while calm")
add("T16_fewshot", {"system": ["fewshot"]}, T)
add("T17_ev_fewshot2", {"instr": E, "system": ["fewshot", "fewshot_timeout"]}, T)
add("T18_ev_hideguide", {"instr": E, "system": ["hide_guide"]}, T)
add("T19_en", {"lang": "en"}, T, "English prompt and instruction")
add("T20_en_ev", {"lang": "en", "instr": E}, T)
add("T21_cot", {"decode": {"mode": "cot"}}, T, "short reasoning before the JSON")
add("T22_ev_cot", {"instr": E, "decode": {"mode": "cot"}}, T)
add("T23_vote", {"decode": {"mode": "vote", "n": 5}}, T, "greedy + 5 samples, majority vote")
add("T24_ev_vote", {"instr": E, "decode": {"mode": "vote", "n": 5}}, T)
add("T25_ev_fallback", {"instr": E, "fallback": "nearest"}, T, "invalid answer -> nearest skin")
add("T26_ev_rules_hide_prog", {"instr": E + ["progress_hint"], "system": ["rules", "hide_guide"]}, T)
add("T27_ev_goal_prog_few", {"instr": E + ["progress_hint"], "system": ["goal", "fewshot", "fewshot_timeout"]}, T)
add("T28_en_ev_rules_prog", {"lang": "en", "instr": E + ["progress_hint"], "system": ["rules"]}, T)
add("T29_ev_prog_cot", {"instr": E + ["progress_hint"], "decode": {"mode": "cot"}}, T)
# --- round 2 combinations of what worked in round 1 (reasoning, English, cleaner prompt, own history)
add("T30_en_cot", {"lang": "en", "decode": {"mode": "cot"}}, T)
add("T31_hist_cot", {"instr": ["history"], "decode": {"mode": "cot"}}, T)
add("T32_en_hist", {"lang": "en", "instr": ["history"]}, T)
# --- own-experience memory built from familiar-split runs (scripts/arena/build_memory.py), never from val
MK, ME = "memory:" + str(HOME / "arena/mem_ko.txt"), "memory:" + str(HOME / "arena/mem_en.txt")
add("M1_mem", {"system": [MK]}, T, "own-experience table by situation and command kind")
add("M2_ev_mem", {"instr": E, "system": [MK]}, T)
add("M3_mem_cot", {"system": [MK], "decode": {"mode": "cot"}}, T)
add("M4_en_mem", {"lang": "en", "system": [ME]}, T)
add("M5_en_mem_cot", {"lang": "en", "system": [ME], "decode": {"mode": "cot"}}, T)
# --- round 4 (12/01): on top of M3 (memory + reasoning), the winner of round 3
COT = {"mode": "cot"}
mem = lambda f: "memory:" + str(HOME / "arena" / f)
add("M6_mem_cot_ev", {"system": [MK], "instr": E, "decode": COT}, T, "M3 + events line")
add("M7_mem_cot_prog", {"system": [MK], "instr": ["progress_hint"], "decode": COT}, T, "M3 + progress / blocked hint (route finding)")
add("M8_mem_cot_hist", {"system": [MK], "instr": ["history"], "decode": COT}, T, "M3 + own commands this episode")
add("M9_mem_cot_hide", {"system": [MK, "hide_guide"], "decode": COT}, T, "M3 + how to choose a hiding spot")
add("M10_mem6_cot", {"system": [mem("mem_ko6.txt")], "decode": COT}, T, "M3 with 6 commands per situation")
add("M13_mem2_cot", {"system": [mem("mem2_ko.txt")], "decode": COT}, T, "memory also from T20 / T21 runs (they use MOVE_TO)")
add("M14_mem2_cot_prog", {"system": [mem("mem2_ko.txt")], "instr": ["progress_hint"], "decode": COT}, T)
add("M16_mem3_cot", {"system": [mem("mem3_ko.txt")], "decode": COT}, T, "memory rebuilt from M3's own familiar runs (second iteration)")
# --- transfer study (12/01): an explicit world card (rules of this world, how to read the caption)
add("W0_world", {"system": ["world"]}, T, "world card + answer format + caption, greedy")
add("W1_world_mem_cot", {"system": ["world", MK], "decode": {"mode": "cot"}}, T, "world card + memory + reasoning")
add("W0e_world_en", {"lang": "en", "system": ["world"]}, T, "English world card")
add("W1e_world_mem_cot_en", {"lang": "en", "system": ["world", ME], "decode": {"mode": "cot"}}, T,
    "English world card + memory + reasoning")
add("T33_threat_ev", {"instr": ["threat_events"]}, T, "experiment 24 in the arena: event line only for hand / alert start")
add("T34_threat_ev_cot", {"instr": ["threat_events"], "decode": {"mode": "cot"}}, T)
# --- eval/deterministic experiments 24 / 25 (need a build with threat_events; the 11/30 16:29 build has none) (home PC launchers), run from ~/arena/ed with that branch's code
ED = str(HOME / "arena/ed")
EDP = "human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1 collision_event=0 threat_events=1"
add("E24_threat_text_nocoll", {}, T, "eval/deterministic 24: threat line, text only, no collision calls", repo=ED, server_args=[], params=EDP)
add("E25_text_memory", {}, T, "eval/deterministic 25: 24 + own-experience memory in calm situations", repo=ED, params=EDP,
    server_args=["--memory", str(HOME / "arena/memory_ed.json"), "--memory-mode", "count", "--memory-calm-only"])
# --- images (all with the events line; compare with I01 and T03)
V = "vlm"
add("I01_ev_img", {"instr": E}, V, "events + the five images")
add("I02_mosq", {"instr": E, "images": {"select": "mosq"}}, V, "mosquito view only")
add("I03_over", {"instr": E, "images": {"select": "over"}}, V, "four overviews only")
add("I04_over_m", {"instr": E, "images": {"select": "over_m"}}, V, "the one overview where M is most visible")
add("I05_mosq_over_m", {"instr": E, "images": {"select": "mosq+over_m"}}, V)
add("I06_mosq_over2_m", {"instr": E, "images": {"select": "mosq+over2_m"}}, V)
add("I07_grid672", {"instr": E, "images": {"grid": True}}, V, "mosquito view + overviews tiled 2x2 (672 px)")
add("I08_grid336", {"instr": E, "images": {"grid": True, "grid_size": 336}}, V, "2x2 grid shrunk to 336 px")
add("I09_captions", {"instr": E, "images": {"captions": True}}, V, "a caption before each image")
add("I10_ring_m", {"instr": E, "images": {"ring_m": True}}, V, "red ring around M")
add("I11_grey_bg", {"instr": E, "images": {"bg": "grey"}}, V, "magenta background -> grey")
add("I12_grey_ring_cap", {"instr": E, "images": {"bg": "grey", "ring_m": True, "captions": True}}, V)
add("I13_size448", {"instr": E}, V, "Unity renders at 448 px", image_size=448)
add("I14_size224", {"instr": E}, V, "Unity renders at 224 px", image_size=224)
add("I15_when_alert", {"instr": E, "images": {"when": "alert"}}, V, "images only while the human is alert")
add("I16_when_notcalm", {"instr": E, "images": {"when": "notcalm"}}, V, "images only on alert, hand or timeout")
add("I17_spatial_guide", {"instr": E, "system": ["spatial_guide"]}, V, "how to read the overviews")
add("I18_image_guide", {"instr": E, "system": ["image_guide"]}, V, "use images for paths / hiding only")
add("I19_describe", {"instr": E, "decode": {"mode": "describe"}}, V, "describe the scene first, then decide with images")
add("I20_describe_text", {"instr": E, "decode": {"mode": "describe_text"}}, V, "describe, then decide from text + description")
add("I21_cot_img", {"instr": E, "decode": {"mode": "cot"}}, V)
add("I22_upscale2", {"instr": E, "images": {"scale": 2.0}}, V, "336 px renders upscaled to 672 px")
add("I23_combo", {"instr": E, "system": ["spatial_guide"], "images": {"select": "mosq+over_m", "ring_m": True, "bg": "grey",
                                                                      "captions": True}}, V)
add("I24_alert_mosq_over_m", {"instr": E, "images": {"select": "mosq+over_m", "when": "notcalm", "ring_m": True}}, V)
# --- autoregressive (11/30, user's idea): condition on the previous decision's images and command too
add("A1_ev_hist_img", {"instr": E + ["history"]}, V, "current images + my earlier commands and what happened (text)")
add("A2_prev_over_m", {"instr": E + ["history"], "prev_images": "over_m"}, V,
    "+ previous overview where M was most visible, and the same camera now, labelled before / now")
add("A3_prev_over_m_mosq", {"instr": E + ["history"], "prev_images": "over_m_mosq"}, V, "A2 + previous mosquito view")
add("A4_prev_all", {"instr": E + ["history"], "prev_images": "all"}, V, "previous 5 images + current 5 images")
add("A5_chat_compact", {"instr": E, "episode_chat": {"past_images": "compact", "past_size": 168}}, V,
    "{I, a}_0..t as a multi-turn chat; past steps: mosquito view + best overview at 168 px; now: 5 images")
add("A6_chat_full", {"instr": E, "episode_chat": {"past_images": "full"}}, V, "{I, a}_0..t, every step with all 5 images")
add("A8_chat_actions_img", {"instr": E, "episode_chat": {"past_images": "none"}}, V,
    "current 5 images + past steps as chat turns with actions (and their text situation), no past images")
add("A7_chat_text", {"instr": E, "episode_chat": {"past_images": "none"}}, T, "{s, a}_0..t as a multi-turn chat, no images")
# --- for the fixed build (render fix): images with reasoning, and eval/deterministic's own image inputs
add("I27_mem_cot_img", {"system": [MK], "decode": {"mode": "cot"}}, V, "M3 (memory + reasoning) with the five images")
add("I28_mem_cot_over_m", {"system": [MK], "decode": {"mode": "cot"}, "images": {"select": "over_m"}}, V,
    "M3 with the one overview where M is most visible")
add("I25_cot_img_noev", {"decode": {"mode": "cot"}}, V, "T21 (reasoning) with the five images")
add("I26_en_img", {"lang": "en", "instr": E}, V, "English + events + five images")
EDP_TOP = EDP + " top_view=1"
add("E26_top_view", {}, V, "eval/deterministic: mosquito view + top view, threat line", repo=ED, server_args=[], params=EDP_TOP)
add("E27_top_view_memory", {}, V, "E26 + memory in calm situations", repo=ED, params=EDP_TOP,
    server_args=["--memory", str(HOME / "arena/memory_ed.json"), "--memory-mode", "count", "--memory-calm-only"])
add("E28_threat_img", {}, V, "eval/deterministic: five images + threat line", repo=ED, server_args=[], params=EDP)
# --- other models (reference: same prompts, bigger or thinking model); one per GPU
add("M01_8b_ev_img", {"instr": E}, V, "Qwen3-VL-8B-Instruct", model=M8B, big=True)
add("M02_8b_ev_noimg", {"instr": E}, T, "Qwen3-VL-8B-Instruct", model=M8B, big=True)
add("M03_4bthink_ev", {"instr": E, "decode": {"mode": "cot", "max_new": 768}}, T, "Qwen3-VL-4B-Thinking", model=M4T, big=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--names", default="", help="comma list of names or prefixes (default: all but big models)")
    ap.add_argument("--big", action="store_true", help="only the big-model candidates")
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--split", default="val")
    ap.add_argument("--episodes", type=int, default=48)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--build", default="", help="another player build (e.g. the one with the room render fix)")
    ap.add_argument("--model", default="", help="model folder for every job (e.g. the 8B)")
    ap.add_argument("--suffix", default="", help="added to every job name (several models in one output folder)")
    ap.add_argument("--lenient", action="store_true", help="also accept plain-text commands (logged as lenient)")
    a = ap.parse_args()
    if a.list:
        for n, c in C.items():
            print(f"{n:28s} {c['condition']:9s} {c['desc']}  {json.dumps(c['cfg'], ensure_ascii=False)}")
        return 0
    if a.names:
        want = a.names.split(",")
        names = [n for n in C if any(n == w or n.startswith(w + "_") or n == w for w in want)]
    else:
        names = [n for n in C if bool(C[n].get("big")) == a.big]
    jobs = []
    for s in a.seeds.split(","):
        for n in names:
            j = {k: v for k, v in C[n].items() if k not in ("desc", "big", "ref")}
            j.update(split=a.split, seed=int(s), episodes=a.episodes)
            if a.build:
                j["build"] = a.build
            if a.model:
                j["model"] = a.model
            if a.suffix:
                j["name"] = j["name"] + "__" + a.suffix
            if a.lenient:
                j["cfg"] = {**j["cfg"], "lenient": True, **({} if j["cfg"] else {"lang": "ko"})}
                j["name"] = j["name"] + "__lenient"
            jobs.append(j)
    # slow decoders first so they do not end up alone at the end
    slow = lambda j: j["cfg"].get("decode", {}).get("mode", "greedy") != "greedy"
    jobs.sort(key=lambda j: (not slow(j), j["condition"] != "vlm"))
    json.dump(jobs, sys.stdout, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Prompt for the VLM planner. The image-free condition uses the same text."""
from __future__ import annotations

import os
from typing import List, Sequence

SYSTEM_PROMPT = (
    "너는 모기 시뮬레이터의 상위 플래너다. 모기는 사람에게 잡히지 않고 피부에 착지해 "
    "흡혈하려 한다. 하위 정책이 실제 비행을 맡고, 너는 다음 지시 하나만 고른다.\n"
    "- APPROACH(피부 ID): 그 피부로 가서 착지하고 흡혈한다.\n"
    "- HIDE(후보 지점 ID): 사람 눈에 보이지 않는 곳으로 가서 멈춘다.\n"
    "- MOVE_TO(후보 지점 ID): 그 지점으로 이동한다. 장애물을 돌아갈 때 쓴다.\n"
    "- EVADE: 다가오는 손에서 멀어진다.\n"
    "'착지 실패'로 표시된 피부는 이번 에피소드에 시간 안에 닿지 못한 곳이다. 다른 피부나 돌아가는 길을 고른다.\n"
    "이미지에는 피부 ID(S1~S5, 하늘색)와 후보 지점 ID(P1~P8, 노란색)가 표시되어 있다. "
    "이미지는 모기 시점 1장과 방 네 모서리에서 본 전경 4장이다.\n"
    "설명 없이 JSON 한 줄만 출력한다."
)

# Experiment (11/29): optional decision rules appended to the system prompt, chosen by the planner server's
# environment (MOSQ_PROMPT_VARIANT=rules). Uses only what the instruction already says (hand moving, alert).
PROMPT_RULES = (
    "\n[판단 규칙]\n"
    "- 손이 '움직이는 중'이면 이미지와 상관없이 EVADE를 고른다.\n"
    "- 사람이 '평온'하면 숨지 말고 APPROACH로 피부에 접근한다. HIDE는 사람이 '경계 중'일 때만 쓴다.\n"
    "- 이미지는 어느 피부나 지점으로 갈지 고를 때 참고하고, 위험 판단은 글로 된 상황을 따른다."
)
_VARIANT = os.environ.get("MOSQ_PROMPT_VARIANT", "")
if _VARIANT == "rules":
    SYSTEM_PROMPT = SYSTEM_PROMPT + PROMPT_RULES
elif _VARIANT == "lessons":
    # Lessons the model wrote itself from its own train-split results (planner_server/lessons.py, observable
    # information only); the file is MOSQ_LESSONS_FILE.
    with open(os.environ["MOSQ_LESSONS_FILE"], encoding="utf-8") as _f:
        SYSTEM_PROMPT = SYSTEM_PROMPT + "\n[지난 실험에서 스스로 정리한 교훈]\n" + _f.read().strip()

NOIMG_NOTE = "이미지는 주어지지 않는다. 글로 된 상황만 보고 고른다."

MAX_NEW_TOKENS = 32


def user_text(instruction: str, use_images: bool) -> str:
    return instruction if use_images else NOIMG_NOTE + "\n" + instruction


def chat_messages(instruction: str, image_paths: Sequence[str], use_images: bool) -> List[dict]:
    """Messages in the transformers / Qwen-VL chat format."""
    content: List[dict] = []
    if use_images:
        content.extend({"type": "image", "image": p} for p in image_paths)
    content.append({"type": "text", "text": user_text(instruction, use_images)})
    return [
        {"role": "system", "content": [{"type": "text", "text": SYSTEM_PROMPT}]},
        {"role": "user", "content": content},
    ]

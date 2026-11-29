"""Prompt for the VLM planner. The image-free condition uses the same text."""
from __future__ import annotations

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

NOIMG_NOTE = "이미지는 주어지지 않는다. 글로 된 상황만 보고 고른다."

# 11/29: rules the planner model wrote for itself from earlier results (planner_server/rules.py), appended to the
# system prompt; empty = none.
RULES_HEADER = "[규칙: 지난 실험 결과를 보고 정리한 규칙. 지금 상황에 맞는 규칙만 따른다]"
_rules = ""


def set_rules(text: str) -> None:
    global _rules
    _rules = (text or "").strip()


FIVE_VIEWS = ("이미지에는 피부 ID(S1~S5, 하늘색)와 후보 지점 ID(P1~P8, 노란색)가 표시되어 있다. "
              "이미지는 모기 시점 1장과 방 네 모서리에서 본 전경 4장이다.")
# 11/30 (top_view): two images
TWO_VIEWS = ("이미지는 2장이다. 1) 모기 시점: 피부 ID(S1~S5, 하늘색)와 후보 지점 ID(P1~P8, 노란색)가 표시되어 있다. "
             "2) 위에서 내려다본 방: 모기(M, 빨강), 사람 머리(H, 흰색), 후보 지점(P, 노란색)이 표시되어 있다.")
assert FIVE_VIEWS in SYSTEM_PROMPT


def system_prompt(n_images: int = 0) -> str:
    base = SYSTEM_PROMPT.replace(FIVE_VIEWS, TWO_VIEWS) if n_images == 2 else SYSTEM_PROMPT
    return base + ("\n\n" + RULES_HEADER + "\n" + _rules if _rules else "")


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
        {"role": "system", "content": [{"type": "text", "text": system_prompt(len(image_paths) if use_images else 0)}]},
        {"role": "user", "content": content},
    ]

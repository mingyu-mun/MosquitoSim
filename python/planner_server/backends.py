"""Planner backends.

mock          no model; answers APPROACH to the nearest skin named in the
              instruction after an optional delay (pipeline tests, no GPU)
transformers  Qwen3-VL in-process with Hugging Face transformers (baseline
              BF16; FP8 / AWQ / GPTQ checkpoints load the same way)
openai        any OpenAI-compatible server, e.g. `vllm serve <model>` with
              prefix caching or quantized checkpoints

The latent-tensor variant C (precomputed vision tokens) plugs in as another
backend that reuses TransformersBackend's model; it is not implemented yet.
"""
from __future__ import annotations

import base64
import json
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mosquitosim.prompt import MAX_NEW_TOKENS, SYSTEM_PROMPT, chat_messages, user_text  # noqa: E402

_SKIN_RE = re.compile(r"(S\d) [^,\n]*? ([\d.]+)m")


class MockBackend:
    name = "mock"

    def __init__(self, delay: float = 0.0) -> None:
        self.model = "mock"
        self.delay = delay

    def generate(self, instruction: str, images: Sequence[str], use_images: bool) -> str:
        if self.delay:
            time.sleep(self.delay)
        skins = [(float(d), s) for s, d in _SKIN_RE.findall(instruction)]
        target = min(skins)[1] if skins else "S1"
        return json.dumps({"subgoal": "APPROACH", "target": target})


class TransformersBackend:
    name = "transformers"

    def __init__(self, model: str, dtype: str = "bfloat16") -> None:
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor

        self.torch = torch
        self.model = model
        torch_dtype = "auto" if dtype == "auto" else getattr(torch, dtype)
        # 12/01: text-only checkpoints (e.g. ALFWorld-trained LLMs) load as causal LMs; images are then dropped
        import json as _json
        from pathlib import Path as _P
        cfg_path = _P(model) / "config.json"
        cfg = _json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
        self.text_only = "vision_config" not in cfg and "visual" not in cfg
        if self.text_only:
            from transformers import AutoModelForCausalLM, AutoTokenizer
            self.net = AutoModelForCausalLM.from_pretrained(model, dtype=torch_dtype, device_map="auto")
            self.processor = AutoTokenizer.from_pretrained(model)
        else:
            # transformers >= 5 calls the argument dtype; 4.x calls it torch_dtype
            try:
                self.net = AutoModelForImageTextToText.from_pretrained(model, dtype=torch_dtype, device_map="auto")
            except TypeError:
                self.net = AutoModelForImageTextToText.from_pretrained(model, torch_dtype=torch_dtype, device_map="auto")
            self.processor = AutoProcessor.from_pretrained(model)
        self.net.eval()

    def flatten(self, messages):
        """Text-only models: message content as one string, images left out."""
        if not self.text_only:
            return messages
        out = []
        for m in messages:
            c = m["content"]
            if isinstance(c, list):
                c = "\n".join(x["text"] for x in c if x.get("type") == "text")
            out.append({"role": m["role"], "content": c})
        return out

    def encode(self, messages):
        msgs = self.flatten(messages)
        if self.text_only:
            if getattr(self.processor, "chat_template", None):
                ids = self.processor.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True,
                                                         return_dict=True, return_tensors="pt")
            else:  # older Llama-2 chat checkpoints without a template (e.g. AgentLM): the Llama-2 [INST] format
                sys_txt = "".join(m["content"] for m in msgs if m["role"] == "system")
                turns, first = [], True
                for m in msgs:
                    if m["role"] == "user":
                        u = (f"<<SYS>>\n{sys_txt}\n<</SYS>>\n\n" if first and sys_txt else "") + m["content"]
                        turns.append(f"[INST] {u} [/INST]")
                        first = False
                    elif m["role"] == "assistant":
                        turns.append(f" {m['content']} </s><s>")
                ids = self.processor("<s>" + "".join(turns), return_tensors="pt", add_special_tokens=False)
            return ids.to(self.net.device)
        return self.processor.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True, return_dict=True,
                                                  return_tensors="pt").to(self.net.device)

    def memory(self) -> str:
        """GPU memory in use, for the server log and the self-test."""
        if not self.torch.cuda.is_available():
            return "cpu"
        gb = 1024 ** 3
        return (f"{self.torch.cuda.get_device_name(0)}: allocated {self.torch.cuda.memory_allocated() / gb:.1f} GB, "
                f"peak {self.torch.cuda.max_memory_allocated() / gb:.1f} GB")

    def generate(self, instruction: str, images: Sequence[str], use_images: bool) -> str:
        messages = chat_messages(instruction, images, use_images and not self.text_only)
        inputs = self.encode(messages)
        with self.torch.inference_mode():
            out = self.net.generate(**inputs, max_new_tokens=MAX_NEW_TOKENS, do_sample=False)
        if self.torch.cuda.is_available():
            self.torch.cuda.synchronize()
        new_tokens = out[:, inputs["input_ids"].shape[1]:]
        return self.processor.batch_decode(new_tokens, skip_special_tokens=True)[0]


class OpenAIBackend:
    name = "openai"

    def __init__(self, url: str, model: str) -> None:
        self.url = url.rstrip("/") + "/chat/completions"
        self.model = model

    def generate(self, instruction: str, images: Sequence[str], use_images: bool) -> str:
        content = []
        if use_images:
            for p in images:
                b64 = base64.b64encode(Path(p).read_bytes()).decode("ascii")
                content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
        content.append({"type": "text", "text": user_text(instruction, use_images)})
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}],
            "max_tokens": MAX_NEW_TOKENS,
            "temperature": 0,
        }
        req = urllib.request.Request(self.url, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        return out["choices"][0]["message"]["content"]


def make_backend(args):
    if args.backend == "mock":
        return MockBackend(args.mock_delay)
    if args.backend == "transformers":
        return TransformersBackend(args.model, args.dtype)
    return OpenAIBackend(args.openai_url, args.model)

import json, glob, sys, os
sys.path.insert(0, os.path.expanduser("~/arena/repo/python/planner_server"))
import torch
from arena import ArenaPlanner
rec = next(json.loads(l) for l in open(glob.glob(os.path.expanduser("~/arena/runs/ALF/ALF_qwen3vl-4b/val_s1/decisions.jsonl"))[0]) if json.loads(l).get("decision", 0) >= 2)
png = sorted(glob.glob(os.path.expanduser("~/arena/probe_states/**/*.png"), recursive=True))[:5]
print("pngs", len(png))
class Tok:
    eos_token_id = 0; pad_token_id = 0
    def encode(self, t, add_special_tokens=False): return [5] * 3
class Proc:
    tokenizer = Tok()
    def batch_decode(self, x, skip_special_tokens=True): return ["<thought>ok</thought>\n<action>approach S1</action>"]
class Net:
    def generate(self, **kw): return torch.cat([kw["input_ids"], torch.ones(1, 4, dtype=torch.long)], 1)
class B:
    torch = torch; processor = Proc(); net = Net(); model = "fake"
    def encode(self, msgs):
        self.msgs = msgs; return {"input_ids": torch.zeros(1, 5, dtype=torch.long)}
b = B()
p = ArenaPlanner(b, {"alfworld": True, "alf_history": 2, "alf_images": True}, "/tmp/alfimg_test")
meta = {"episode": rec["episode"], "decision": rec["decision"], "events": rec["events"], "view": rec["view"]}
out, det = p.generate("", png, True, meta)
print(out, {k: v for k, v in det.items() if k != "prompt"})
print([c["type"] + (":" + c["text"][:60] if c["type"] == "text" else "") for c in b.msgs[0]["content"]])

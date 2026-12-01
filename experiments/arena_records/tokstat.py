import json, sys, glob, statistics as st
from transformers import AutoTokenizer
tok = AutoTokenizer.from_pretrained(sys.argv[1])
for pat in sys.argv[2:]:
    fs = sorted(glob.glob(pat))[:1]
    for f in fs:
        rs = [json.loads(l) for l in open(f)]
        rs = [r for r in rs if r.get("detail")]
        pin = [len(tok.encode((r["detail"].get("prompt") or r.get("instruction") or ""))) for r in rs[:80]]
        rw = []
        for r in rs[:80]:
            raw = r["detail"].get("raw"); raw = raw[0] if isinstance(raw, list) else (raw or r.get("raw") or "")
            rw.append(len(tok.encode(str(raw))))
        svc = [r["service_time"] for r in rs if r.get("service_time")]
        print(f, "n", len(rs), "in~", int(st.mean(pin)), "out", int(st.mean(rw)), "max", max(rw),
              "service s", round(st.mean(svc), 2), "decisions/ep", round(len(rs) / 48, 1))

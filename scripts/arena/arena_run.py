#!/usr/bin/env python3
"""Arena runner (11/30, Linux server): runs planner candidates in parallel, a few per GPU.

    python3 scripts/arena/arena_run.py --jobs jobs.json --out ~/arena/runs/R1 --slots 0,0,1,1,2,2

jobs.json: [{"name": ..., "cfg": {...arena config...}, "condition": "vlm" | "vlm_noimg" | "fixed" | ...,
             "split": "val", "seed": 1, "episodes": 48, "image_size": 336, "model": "<folder>"}]

Each slot owns a planner port and a Unity port. A job whose episodes.csv exists is skipped (resume).
Before a job starts on a GPU, the runner checks that no other user's process is on that GPU; if one is, the
slot waits (the server is shared).
Uses the venvs, model, build and policy of ~/MosquitoSim (MOSQ_HOME) and this checkout's Python code.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import pwd
import queue
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

HOME = Path(os.environ.get("MOSQ_HOME", Path.home() / "MosquitoSim"))
REPO = Path(__file__).resolve().parents[2]
PARAMS = "human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1"
ME = pwd.getpwuid(os.getuid()).pw_name
LOCK = threading.Lock()
PORT_BASE = 9100


def say(out: Path, msg: str) -> None:
    line = time.strftime("%H:%M:%S ") + msg
    with LOCK:
        print(line, flush=True)
        with open(out / "arena_log.txt", "a", encoding="utf-8") as f:
            f.write(line + "\n")


def foreign_on_gpu(gpu: int) -> list:
    """Processes of other users on this GPU."""
    try:
        uuid = subprocess.run(["nvidia-smi", "-i", str(gpu), "--query-gpu=uuid", "--format=csv,noheader"],
                              capture_output=True, text=True, timeout=30).stdout.strip()
        apps = subprocess.run(["nvidia-smi", "--query-compute-apps=gpu_uuid,pid", "--format=csv,noheader"],
                              capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return []
    bad = []
    for line in apps.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 2 or parts[0] != uuid:
            continue
        try:
            owner = pwd.getpwuid(os.stat(f"/proc/{parts[1]}").st_uid).pw_name
        except Exception:
            owner = "?"
        if owner != ME:
            bad.append((parts[1], owner))
    return bad


def health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def summarize(run_dir: Path) -> dict:
    eps = list(csv.DictReader(open(run_dir / "episodes.csv", encoding="utf-8")))
    dec = [json.loads(l) for l in open(run_dir / "decisions.jsonl", encoding="utf-8")]
    c = lambda k: sum(r[k] == "True" for r in eps)
    st = [d.get("service_time") or 0 for d in dec]
    return {"n": len(eps), "success": c("success"), "caught": c("caught"), "timeout": c("timeout"),
            "decisions": len(dec), "invalid": sum(1 for d in dec if not d.get("valid")),
            "mean_service": round(sum(st) / max(1, len(st)), 2)}


def run_job(job: dict, slot: int, gpu: int, out: Path) -> None:
    name, split, seed = job["name"], job.get("split", "val"), int(job.get("seed", 1))
    # 11/30: a job may run another checkout's code (e.g. eval/deterministic) with its own server flags
    repo = Path(job["repo"]).expanduser() if job.get("repo") else REPO
    rd = out / name / f"{split}_s{seed}"
    cond = job.get("condition", "vlm")
    final = rd / "result.json"
    if final.exists():
        return
    if rd.exists():
        shutil.rmtree(rd)
    rd.mkdir(parents=True)
    while True:
        bad = foreign_on_gpu(gpu)
        if not bad:
            break
        say(out, f"slot {slot}: GPU {gpu} has other users' processes {bad}; waiting")
        time.sleep(60)
    pport, uport = PORT_BASE + 20 * slot, PORT_BASE + 10 + 20 * slot
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    vgl = HOME.parent / "vgl" / "root"
    env["PATH"] = f"{vgl}/opt/VirtualGL/bin:" + env.get("PATH", "")
    env["LD_LIBRARY_PATH"] = f"{vgl}/usr/lib"
    env["MOSQ_UNITY_ARGS"] = f"-force-glcore -screen-width 640 -screen-height 480 -screen-fullscreen 0 -logFile {rd}/player.log"
    env["MOSQ_UNITY_TIMEOUT"] = "600"
    server = None
    t0 = time.time()
    try:
        if cond.startswith("vlm"):
            (rd / "cfg.json").write_text(json.dumps(job.get("cfg", {}), ensure_ascii=False, indent=1), encoding="utf-8")
            model = job.get("model") or str(HOME / "models" / "Qwen3-VL-4B-Instruct")
            senv = dict(env, CUDA_VISIBLE_DEVICES=str(gpu))
            sargs = (["--arena", str(rd / "cfg.json")] if "server_args" not in job
                     else [a.replace("{RUN}", str(rd)) for a in job["server_args"]])
            server = subprocess.Popen(
                [str(HOME / ".venv-planner/bin/python"), "-u", str(repo / "python/planner_server/server.py"),
                 "--backend", "transformers", "--model", model, "--warmup", "1", "--port", str(pport)] + sargs,
                stdout=open(rd / "server_out.txt", "w"), stderr=open(rd / "server_err.txt", "w"), env=senv,
                start_new_session=True)
            t = 0
            while not health(pport) and t < 900 and server.poll() is None:
                time.sleep(2)
                t += 2
            if not health(pport):
                say(out, f"FAILED {name} {split} s{seed}: planner server did not come up")
                return
        args = [str(HOME / ".venv/bin/python"), "-u", str(repo / "python/evaluation/evaluate.py"),
                "--env", job.get("build") or str(HOME / "builds/linux/MosquitoSim.x86_64"), "--port", str(uport),
                "--planner-url", f"http://127.0.0.1:{pport}",
                "--policy", str(HOME / "policies/stage2_collision/Mosquito_s1.onnx"), "--stage", "2",
                "--split", split, "--condition", cond, "--episodes", str(job.get("episodes", 48)),
                "--rooms", str(job.get("rooms", 16)), "--eval-seed", str(seed), "--latency", "fixed:0",
                "--image-size", str(job.get("image_size", 336)), "--out", str(rd / "eval")]
        for kv in (job.get("params") or PARAMS).split():
            args += ["--param", kv]
        cmd = ["xvfb-run", "-a", "-s", "-screen 0 800x600x24"]
        if cond == "vlm":
            cmd += ["vglrun", "-d", "egl"]
        say(out, f"slot {slot} gpu {gpu}: {name} {split} s{seed} started")
        rc = subprocess.run(cmd + args, cwd=str(repo), env=env, stdout=open(rd / "eval.txt", "w"),
                            stderr=open(rd / "eval_err.txt", "w"), timeout=int(job.get("max_seconds", 5400))).returncode
        runs = list((rd / "eval").glob("*/episodes.csv"))
        if rc != 0 or not runs:
            say(out, f"FAILED {name} {split} s{seed}: exit {rc} (eval_err.txt)")
            return
        src = runs[0].parent
        for f in ("episodes.csv", "decisions.jsonl", "meta.json"):
            shutil.copy(src / f, rd / f)
        if not job.get("keep_images"):
            shutil.rmtree(src / "images", ignore_errors=True)
        res = {"name": name, "split": split, "seed": seed, "condition": cond, **summarize(rd),
               "wall": round(time.time() - t0)}
        final.write_text(json.dumps(res), encoding="utf-8")
        say(out, f"done {name} {split} s{seed}: {res['success']}/{res['n']} success, caught {res['caught']}, "
                 f"timeout {res['timeout']}, invalid {res['invalid']}/{res['decisions']}, {res['wall']} s")
    except subprocess.TimeoutExpired:
        say(out, f"FAILED {name} {split} s{seed}: timed out")
    finally:
        if server is not None:
            try:
                os.killpg(server.pid, 15)
            except Exception:
                pass
            server.wait(timeout=60)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--slots", default="0,0,1,1,2,2", help="GPU index per parallel slot")
    ap.add_argument("--port-base", type=int, default=9100, help="use another base when two runners overlap")
    a = ap.parse_args()
    global PORT_BASE
    PORT_BASE = a.port_base
    out = Path(a.out).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    jobs = json.loads(Path(a.jobs).read_text(encoding="utf-8"))
    shutil.copy(a.jobs, out / "jobs.json") if Path(a.jobs).resolve() != (out / "jobs.json").resolve() else None
    q: "queue.Queue" = queue.Queue()
    # big models first get a whole GPU: they run in slots whose GPU index appears once in the list
    for j in jobs:
        q.put(j)
    gpus = [int(g) for g in a.slots.split(",")]
    say(out, f"{len(jobs)} jobs, slots {gpus}, code {REPO}")

    def worker(slot: int, gpu: int) -> None:
        while True:
            try:
                job = q.get_nowait()
            except queue.Empty:
                return
            try:
                run_job(job, slot, gpu, out)
            except Exception as e:  # keep the other jobs going
                say(out, f"FAILED {job.get('name')}: {e!r}")
            # stagger: two players starting at the same moment on one GPU have collided before
            time.sleep(2)

    threads = []
    for i, g in enumerate(gpus):
        th = threading.Thread(target=worker, args=(i, g), daemon=True)
        th.start()
        threads.append(th)
        time.sleep(5)
    for th in threads:
        th.join()
    rows = [json.loads(p.read_text()) for p in out.glob("*/*/result.json")]
    rows.sort(key=lambda r: (-r["success"], r["name"]))
    with open(out / "summary.csv", "w", newline="", encoding="utf-8") as f:
        if rows:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    say(out, f"all done: {len(rows)} results -> {out / 'summary.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

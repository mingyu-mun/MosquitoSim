#!/usr/bin/env bash
# Downloads reference models for the arena (not the main 4B, which is already in ~/MosquitoSim/models).
PY=~/MosquitoSim/.venv-planner/bin/python
for m in Qwen3-VL-8B-Instruct Qwen3-VL-4B-Thinking; do
  $PY -c "from huggingface_hub import snapshot_download as s; s(\"Qwen/$m\", local_dir=\"$HOME/arena/models/$m\")" && echo "$m done"
done

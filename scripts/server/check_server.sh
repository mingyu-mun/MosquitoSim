#!/usr/bin/env bash
# Server check for MosquitoSim (11/30). Prints what the evaluation needs; changes nothing.
#   bash check_server.sh > server_check.txt 2>&1
echo "== date / host";            date; hostname
echo "== OS";                     (cat /etc/os-release 2>/dev/null | head -4); uname -r
echo "== CPU / RAM";              nproc; free -g | head -2
echo "== disk (home, /tmp)";      df -h "$HOME" /tmp 2>/dev/null
echo "== GPUs";                   nvidia-smi --query-gpu=index,name,memory.total,memory.used,utilization.gpu,driver_version --format=csv 2>&1
echo "== GPU processes";          nvidia-smi --query-compute-apps=gpu_uuid,pid,process_name,used_memory --format=csv 2>&1 | head -20
echo "== CUDA (nvcc)";            (nvcc --version 2>/dev/null | tail -2) || echo "no nvcc (fine if PyTorch wheels bring CUDA)"
echo "== python";                 for p in python3 python3.10 python3.11 python3.12; do command -v $p >/dev/null && echo "$p: $($p --version 2>&1) $(command -v $p)"; done
echo "== conda";                  (command -v conda && conda --version) 2>&1 | head -2
echo "== venv module";            python3 -c "import venv; print('ok')" 2>&1
echo "== git";                    git --version 2>&1
echo "== internet: pip / github / huggingface"
for u in https://pypi.org/simple/ https://github.com https://huggingface.co; do
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 8 "$u"); echo "$u -> $code"
done
echo "== display / rendering (only needed for image conditions)"
echo "DISPLAY=$DISPLAY"; command -v Xvfb xvfb-run 2>&1; (vulkaninfo --summary 2>/dev/null | head -8) || echo "no vulkaninfo"
echo "== Unity player libs"
for l in libGL.so.1 libvulkan.so.1 libX11.so.6 libXrandr.so.2 libXcursor.so.1; do ldconfig -p 2>/dev/null | grep -q "$l" && echo "$l yes" || echo "$l NO"; done
echo "== ports 5005-5100 / 8008-8010 in use"
(ss -ltn 2>/dev/null || netstat -ltn 2>/dev/null) | grep -E ':(50[0-9][0-9]|5100|800[89]|8010)\b' || echo "none"
echo "== user limits";            ulimit -n; id
echo "== done"

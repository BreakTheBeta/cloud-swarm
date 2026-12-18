#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec 9>.run.lock
if ! flock -n 9; then
  echo "Cloud Swarm is already starting or running at http://127.0.0.1:8791/"
  exit 0
fi
model=models/SmolSwarm-9B-Mixed-Q8_K_XL.gguf
[[ -f "$model" ]] || ./download.sh
d=${OLLAMA_LIB_DIR:-/usr/local/lib/ollama}
export GGML_BACKEND_PATH=$d/cuda_v13/libggml-cuda.so
export LD_LIBRARY_PATH=$d:$d/cuda_v13${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
free=$(nvidia-smi --id=0 --query-gpu=memory.free --format=csv,noheader,nounits)
# 10,422 MiB weights + 201 MiB state + 32 MiB fixed workspace.
# Four slots together need 68 MiB KV + 16.5 MiB workspace per additional Ki tokens per slot.
k=128
while (( k >= 8 && 10655 + 85*k + 1536 > free )); do k=$((k-8)); done
if (( k < 8 )); then echo "Insufficient VRAM. Free at least 12.6 GiB and retry."; exit 1; fi
export SLOT_K=$k
LLAMA_API_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))")
export LLAMA_API_KEY
echo "Starting Mixed Q8 XL · 4 × ${k}K · $free MiB free"
"$d/llama-server" -m "$model" --alias smolswarm --host 127.0.0.1 --port 8792 \
  --fit off -ngl 999 -fa on -ctk q8_0 -ctv q8_0 -np 4 -c $((4096*k)) \
  --ctx-checkpoints 4 -b 512 -ub 256 --cache-ram 512 --jinja --reasoning off \
  --no-mmproj --no-webui --sleep-idle-seconds 900 >runtime.log 2>&1 &
engine=$!
cleanup(){
  if [[ -n "${web:-}" ]]; then kill "$web" 2>/dev/null || true; fi
  kill "$engine" 2>/dev/null || true
  wait || true
}
trap cleanup EXIT
trap 'exit 0' TERM INT
for attempt in {1..600}; do
  if ! kill -0 "$engine" 2>/dev/null; then tail -30 runtime.log; exit 1; fi
  if curl -fs http://127.0.0.1:8792/health >/dev/null; then break; fi
  sleep 1
done
curl -fs http://127.0.0.1:8792/health >/dev/null || { tail -30 runtime.log; exit 1; }
.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8791 --no-access-log --no-proxy-headers &
web=$!
wait -n "$web" "$engine"

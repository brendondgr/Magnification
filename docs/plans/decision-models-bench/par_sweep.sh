#!/usr/bin/env bash
# Sweep llama-server parallel slots for each d3 model; one server at a time on port 9940.
S=/tmp/claude-1000/-home-bdgr-Agents-Magnification/2ca345c8-d229-4d69-a19c-9ba9af0b4623/scratchpad
R=/home/bdgr/Agents/Magnification
BIN=/home/bdgr/Models/LLMs/runtime/llama.cpp/bin/llama-b11602/llama-server
M=/home/bdgr/Models/LLMs/models/vllm-d3
export AMD_VULKAN_ICD=RADV
cd "$S"

run() {  # label model np ub extra...
  local label=$1 model=$2 np=$3 ub=$4; shift 4
  local ctx=$(( np * 4096 ))
  $BIN -m "$M/$model" --host 127.0.0.1 --port 9940 -c $ctx -b $ub -ub $ub -np $np -kvu "$@" \
      > "$S/par_server.log" 2>&1 &
  local pid=$!
  for i in $(seq 1 120); do curl -sf -m 2 localhost:9940/health >/dev/null && break; sleep 1; done
  if ! curl -sf -m 2 localhost:9940/health >/dev/null; then
    echo "[$label np=$np] SERVER FAILED: $(grep -iE 'error|fail|alloc' $S/par_server.log | tail -2)"
  else
    $R/.venv/bin/python -I par_bench.py "$R/data/magnificiation.db" 9940 "$label" "$np" \
      || echo "[$label np=$np] CLIENT FAILED"
  fi
  kill $pid; wait $pid 2>/dev/null
}

for np in 1 4 16 32 64 100; do
  ub=$(( np >= 16 ? 32768 : 8192 ))
  run lite-gpu vllm-d3-lite-Q8_0.gguf $np $ub -ngl 99
done
run lite-gpu-ub64k vllm-d3-lite-Q8_0.gguf 64 65536 -ngl 99
for np in 1 16 64; do
  ub=$(( np >= 16 ? 32768 : 8192 ))
  run nano-gpu vllm-d3-nano-Q8_0.gguf $np $ub -ngl 99
  run mini-gpu vllm-d3-mini-Q4_K_M.gguf $np $ub -ngl 99
done
run lite-cpu vllm-d3-lite-Q8_0.gguf 16 32768 --device none -ngl 0 -t 16
echo "SWEEP DONE"

#!/usr/bin/env bash
# Launches the Direct and CoT single-LLM baselines (5 models x 3 strategies
# x {direct, cot} = 30 configurations) on the human-written-intent study, in
# parallel, same pattern as eval/launch_human_study.sh (the main
# pipeline + ablation). Logs go to eval/baselines/results_human/logs/.
#
# Usage (from the project root):
#   bash eval/launch_human_study_baselines.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MODELS=(
  "google/gemini-2.5-flash-lite"
  "openai/gpt-oss-120b"
  "openai/gpt-oss-20b"
  "meta-llama/llama-3.3-70b-instruct"
  "mistralai/mistral-small-3.2-24b-instruct"
)
STRATEGIES=(zero_shot one_shot few_shot)
BASELINES=(direct cot)

LOG_DIR="eval/baselines/results_human/logs"
mkdir -p "$LOG_DIR"

for model in "${MODELS[@]}"; do
  model_tag="${model//\//-}"
  for strategy in "${STRATEGIES[@]}"; do
    for baseline in "${BASELINES[@]}"; do
      tag="${baseline}__${model_tag}__${strategy}"
      log_file="$LOG_DIR/${tag}.log"
      PYTHONPATH=src venv/bin/python3 "eval/baselines/run_batch.py" 78 \
        --baseline "$baseline" \
        --intent-file intent/intents_human.json \
        --scenario-ids-file intent/intents_human.json \
        --exclude-scenario-ids ARVR-000311,ARVR-000333,ARVR-000415 \
        --results-dir eval/baselines/results_human \
        --model "$model" --prompt-strategy "$strategy" \
        > "$log_file" 2>&1 &
      disown
      echo "Launched: $tag (PID $!) -> $log_file"
    done
  done
done

echo
echo "All 30 launched. Check progress with: tail -f $LOG_DIR/*.log"

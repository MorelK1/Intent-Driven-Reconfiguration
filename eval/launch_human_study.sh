#!/usr/bin/env bash
# Launches all 30 configurations (5 models x 3 strategies x {pipeline, ablation})
# of the human-written-intent study in parallel, each as a background process.
# Logs go to eval/results_human/logs/ (created here), one file per
# configuration, so progress/errors for any one run can be checked without
# disturbing the others.
#
# Usage (from the project root):
#   bash eval/launch_human_study.sh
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

LOG_DIR="eval/results_human/logs"
mkdir -p "$LOG_DIR"

for model in "${MODELS[@]}"; do
  model_tag="${model//\//-}"
  for strategy in "${STRATEGIES[@]}"; do
    for ablation_flag in "" "--skip-necessity-checker"; do
      suffix=""
      if [ -n "$ablation_flag" ]; then suffix="__ablation"; fi
      tag="${model_tag}__${strategy}${suffix}"
      log_file="$LOG_DIR/${tag}.log"
      PYTHONPATH=src venv/bin/python3 eval/run_batch_full_graph.py 78 \
        --intent-file intent/intents_human.json \
        --scenario-ids-file intent/intents_human.json \
        --exclude-scenario-ids ARVR-000311,ARVR-000333,ARVR-000415 \
        --results-dir eval/results_human \
        --model "$model" --prompt-strategy "$strategy" \
        $ablation_flag \
        > "$log_file" 2>&1 &
      disown
      echo "Launched: $tag (PID $!) -> $log_file"
    done
  done
done

echo
echo "All 30 launched. Check progress with: tail -f $LOG_DIR/*.log"
echo "Or wait for all to finish: wait"

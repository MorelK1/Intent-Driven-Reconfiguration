# Intent-Driven Reconfiguration for Evolving QoS Requirements in the Cloud-Edge Continuum

Given a natural-language operator intent (e.g. "object recognition now needs
4.5 GB of memory"), the pipeline extracts its structured requirements,
checks whether the current placement of services across nodes still
satisfies them, and - only if not - searches for a new placement that does,
using an exact CP-SAT solver (provably optimal, or a minimal set of
conflicting constraints if no placement exists). A final step turns the
decision into a short natural-language explanation.

The pipeline is built as a **LangGraph** graph with four stages: intent
grounding (requirement extraction) → necessity checker → decision engine →
explanation.

## Contents

| Folder | What it contains |
|---|---|
| `src/agent/` | The pipeline itself: intent grounding (`nodes/intent_grounding.py`), necessity checker (`nodes/necessity_checker.py`), decision engine (`nodes/decision_engine_cp_sat.py`, CP-SAT - provably optimal placement, or a minimal unsatisfiable subset via `utils/infeasibility_diagnosis.py` when no placement exists), and explanation generation (`nodes/explanation.py`). Assembled as a LangGraph graph in `graph.py`. |
| `eval/system_model/` | The system model (nodes, links, services, flows - `loader.py` adapts them onto the schemas in `src/agent/model/schemas.py`) shared by every script below. |
| `eval/benchmark/` | The 500-scenario benchmark (`scenarios.json`): each scenario pairs a natural-language-intent-worthy requirement change with its ground-truth decision, placement, and minimal number of migrations. |
| `eval/benchmark_generation/` | The generator that produces `eval/benchmark/` and `eval/system_model/` (`build_benchmark_normalized.py` + `benchmark_model_normalized.py`, `-n 500 --stay-ratio 0.38 --offload-ratio 0.49 --infeasible-ratio 0.13 --seed 42` reproduces `eval/benchmark/scenarios.json` exactly), its raw infrastructure/placement inputs, and `check_normalized_system.py` for validating the system model it builds on. |
| `intent/` | The natural-language intent written for each of the 500 synthetic scenarios (`intents.json`), the generation methodology (`intent_generation_report.md`, and the fuller `methodologie_generation_intents.pdf`/`.tex`) and validation reports, and the validator itself (`intent_store.py`). Also the human-written-intents study: `select_human_scenarios.py`/`adapt_human_submissions.py`/`derive_mentions_from_submission.py` turn raw participant submissions into `intents_human.json` (97 usable intents, after manual review, over a stratified subset of the 500 scenarios - see `human_manual_review.json`/`human_unclear_queue.json`/`human_extraction_failures.json` for what got excluded and why). `sota/` keeps background reading on data-to-text generation, unrelated to the pipeline's code. |
| `eval/baselines/` | Baselines compared against the pipeline: two LLM-only ones, Direct (one-shot decision) and Chain-of-Thought (`direct llm/`, `cot/`), plus three non-LLM ones - rule-based extraction (`rule_based/extractor.py`) combined with either the real CP-SAT decision engine (`rulebased_cpsat/`) or a naive greedy repair heuristic (`rulebased_greedy/`, `greedy_decision/solver.py`), and an LLM-extraction + greedy-decision hybrid (`llm_greedy/`) isolating whether CP-SAT's optimality (not just the LLM) is what's earning its keep. Shared independent verifier `verifier.py` (reuses the pipeline's own feasibility checks, never trusts a baseline's self-reported placement). `scoring_nonllm.py`/`.ipynb` and `plot_fig2_with_rulebased.py` score/plot the non-LLM baselines into `eval_outputs_nonllm/` as a separate pass from `scoring.ipynb` (same reasoning as above: avoid touching the notebook's already-working cells while this was still being validated). |
| `eval/run_batch_full_graph.py`, `run_sample_full_graph.py` | Run the full pipeline over a batch (or one) scenario(s), model, and prompting strategy; `--skip-necessity-checker` runs the ablation (ties directly into the same runner, lands in `<results-dir>_ablation`). `--intent-file`/`--scenario-ids-file`/`--exclude-scenario-ids`/`--results-dir` point the same runner at an alternate intent set (e.g. the human-written one below) instead of the synthetic 500; `--no-explanation` skips explanation generation when only extraction/decision correctness is being scored. The same four flags exist on every baseline's `run_batch.py`/`run_sample.py` too (direct/cot, rulebased_cpsat, rulebased_greedy). |
| `eval/run_reference_decision.py` | Computes the deterministic optimum for every scenario - necessity checker + decision engine run directly on the scenario's ground-truth requirements, no LLM anywhere - used as the reference every approach's migration count is compared against. |
| `eval/rerun_failed_full_graph.py`, `eval/baselines/rerun_failed.py` | Re-run only the scenarios that failed (rate-limit, transient API error) in a given results file, in place. |
| `eval/run_scenario_intent.py` | A single manual sanity check of one real intent against one scenario. |
| `eval/launch_human_study.sh`, `launch_human_study_baselines.sh` | Drive the full grid (5 models × 3 strategies, pipeline + ablation + direct + cot + both rule-based baselines) over the 97 human-written intents instead of the synthetic 500, via the flags above. |
| `eval/results/`, `eval/results_ablation/`, `eval/baselines/results/` | Raw per-scenario records - full pipeline, pipeline without the necessity checker, and the LLM baselines - for every one of 5 models × 3 prompting strategies (15,000 records each pair of folders), over the synthetic 500. |
| `eval/results_human/`, `eval/results_human_ablation/`, `eval/baselines/results_human/`, `eval/baselines/rulebased_cpsat/results_human/`, `eval/baselines/rulebased_greedy/results_human/` | The same, over the 97 human-written intents instead. |
| `eval/results_reference/` | The deterministic reference decision for all 500 scenarios (see `run_reference_decision.py` above). |
| `eval/scoring.ipynb` | The scoring notebook, **executed**: extraction performance (precision/recall/F1/exact-match, recall by requirement explicitness) and end-to-end reconfiguration performance (decision accuracy, real feasibility, optimality gap, reconfiguration cost, latency, token cost), for every model × strategy × approach - on the synthetic 500, the human-written 97, and the pooled 597 (500 + 97, a straight concatenation, not a re-weighted average) - the code that produces every table and figure in `eval/eval_outputs/`, not a one-off script. |
| `eval/eval_outputs/` | The tables (CSV/JSON/MD) and figures (PNG) produced by `scoring.ipynb`, in three variants per metric (plain = synthetic 500, `_human` = 97, `_pooled597` = 597). |
| `eval/scalability/solver_scalability.py` | CP-SAT scaling probe, no LLM: placement-solve time and MUS-diagnosis time (`infeasibility_diagnosis.diagnose_infeasibility`, timed separately) at N=20/50/100/250 candidate nodes, over all 500 scenarios' ground-truth requirements fed directly to the same constraint builders `decision_engine_cp_sat_node` uses. Infra is the real 9-node candidate core (`eval/system_model/loader.py`'s own restriction) plus a synthetic pool grown by a single un-reseeded RNG (strict nesting: each N's infra is a superset of the smaller N's, so adding nodes can only add placement options) where each new node attaches to 3 existing nodes chosen at random (not one hub, so connectivity actually densifies with N). |
| `tests/` | Unit tests for the pipeline's structured nodes (necessity checker, decision engine, infeasibility diagnosis, requirement validation) and the explanation prompt — fixtures are built inline, no external data. |

## Setup

```bash
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then fill in OPENROUTER_API_KEY at minimum
```

## How to run

```bash
# tests (no network)
PYTHONPATH=src venv/bin/python3 -m pytest tests -q

# the full pipeline on N scenarios of the benchmark
PYTHONPATH=src venv/bin/python3 eval/run_batch_full_graph.py N \
    --model <openrouter-model> --prompt-strategy {zero_shot,one_shot,few_shot}

# the same, without the necessity checker (ablation)
PYTHONPATH=src venv/bin/python3 eval/run_batch_full_graph.py N \
    --model <openrouter-model> --prompt-strategy few_shot --skip-necessity-checker

# a baseline on the same scenarios/models
PYTHONPATH=src venv/bin/python3 "eval/baselines/run_batch.py" --baseline {direct,cot} N \
    --model <openrouter-model> --prompt-strategy {zero_shot,one_shot,few_shot}

# the deterministic reference optimum (no LLM, runs in a few seconds)
PYTHONPATH=src venv/bin/python3 eval/run_reference_decision.py

# regenerate every table/figure in eval/eval_outputs/ from the raw results above
cd eval && jupyter nbconvert --to notebook --execute --inplace scoring.ipynb

# the full pipeline on the 97 human-written intents instead of the synthetic 500
PYTHONPATH=src venv/bin/python3 eval/run_batch_full_graph.py 97 \
    --model <openrouter-model> --prompt-strategy few_shot \
    --intent-file intent/intents_human.json --scenario-ids-file intent/intents_human.json \
    --results-dir eval/results_human

# the solver scalability probe (no LLM, ~3h for the full N=20/50/100/250 sweep)
PYTHONPATH=src venv/bin/python3 eval/scalability/solver_scalability.py

# regenerate eval/benchmark/scenarios.json from scratch (reproduces it exactly)
cd eval/benchmark_generation && python3 build_benchmark_normalized.py \
    -n 500 --stay-ratio 0.38 --offload-ratio 0.49 --infeasible-ratio 0.13 --seed 42 \
    --output-dir /tmp/benchmark_check
```

## Not included, and why

- **`.env`** - holds `OPENROUTER_API_KEY`; never committed. Copy `.env.example` and fill it in (see Setup above).

## Data sources

`eval/system_model/nodes.csv` and `links.csv` are adapted from an ECSP-Sim-derived reference infrastructure (see `eval/system_model/loader.py`'s own notes on the adaptation).

Every non-`.py` file in `eval/benchmark_generation/` (the raw infrastructure, topology, application, and placement inputs, and the normalized system model derived from them) originates from ECSP-Sim:

> M. G. Herabad, J. Taheri, B. S. Ahmed, and C. Curescu, "Optimal Placement of Edge-to-Cloud AR/VR Services with Reconfiguration Cost," in *2024 IEEE/ACM 17th International Conference on Utility and Cloud Computing (UCC)*, Dec. 2024, pp. 37-46. doi: 10.1109/UCC63386.2024.00015.

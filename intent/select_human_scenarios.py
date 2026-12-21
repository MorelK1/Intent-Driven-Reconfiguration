"""Selects 100 of the 500 ARVR benchmark scenarios for the human-written
intent study, and precomputes the exact unit conversions a writer might use
for each requirement (value already converted, nothing left to calculate by
hand -- see PROMPT_GENERATION_INTENTS.md: a wrong conversion by a rédacteur
changes the requirement itself, not just its wording).

Only unit alternatives that stay in a sensible range for this benchmark's
actual value ranges (checked: ram 2.17-13 GB, cpu 3.22-16 vCPU, latency
292-530 ms) are included -- TB/us would give absurd fractions or huge
numbers here.

Writer assignment (blocks, overlap scenarios, which unit/identifier policy
a given card uses) is the site's own job, not this script's -- this just
selects the 100 and attaches, per requirement, both the untouched canonical
data (unit/new_value/baseline_value exactly as in scenarios.json) and the
precomputed alternative-unit conversions alongside it.

Reads eval/benchmark/scenarios.json + eval/system_model/{services,flows}.json.
Writes intent/human_scenarios.json.

Usage (from the project root):
    venv/bin/python3 intent/select_human_scenarios.py
"""
import json
import random
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS_PATH = ROOT / "eval" / "benchmark" / "scenarios.json"
SERVICES_PATH = ROOT / "eval" / "system_model" / "services.json"
FLOWS_PATH = ROOT / "eval" / "system_model" / "flows.json"
OUT_PATH = Path(__file__).parent / "human_scenarios.json"

N_TOTAL = 100
SEED = 20261126  # fixed so re-running this script always yields the same selection

UNIT_ALTS = {
    "cpu": [("vCPU", Decimal(1)), ("millicores", Decimal(1000))],
    "ram": [("GB", Decimal(1)), ("MB", Decimal(1000))],
    "e2e_latency": [("ms", Decimal(1)), ("seconds", Decimal("0.001"))],
}
COMPARATOR_SYMBOL = {"gte": "≥", "lte": "≤"}


def fmt(x: Decimal) -> str:
    return format(x.normalize(), "f")


def stratum_key(scenario):
    return (scenario["decision"], len(scenario["requirements"]))


def stratified_sample(scenarios, n, rng):
    """Proportional allocation per (decision, n_requirements) cell, largest-
    remainder method so the 100 total is hit exactly even when n*|cell|/500
    isn't an integer."""
    by_stratum = defaultdict(list)
    for s in scenarios:
        by_stratum[stratum_key(s)].append(s)
    total = len(scenarios)

    selected, leftovers = [], []
    for key, group in by_stratum.items():
        rng.shuffle(group)
        exact = n * len(group) / total
        take = int(exact)
        selected.extend(group[:take])
        leftovers.append((exact - take, group[take:]))

    leftovers.sort(key=lambda r: r[0], reverse=True)
    i = 0
    while len(selected) < n and i < len(leftovers):
        _, remaining = leftovers[i]
        if remaining:
            selected.append(remaining.pop(0))
        i += 1
    assert len(selected) == n, f"expected {n}, got {len(selected)}"
    return selected


def convert(value, factor):
    return fmt(Decimal(repr(value)) * factor)


def build_requirement(req, services_by_id, flows_by_id):
    kpi = req["kpi_type"]
    target_name = (
        services_by_id[req["target_id"]]["name"] if req["target_type"] == "service"
        else flows_by_id[req["target_id"]]["name"]
    )
    conversions = [
        {"unit": unit_label, "new_value": convert(req["new_value"], factor),
         "current_value": convert(req["baseline_value"], factor)}
        for unit_label, factor in UNIT_ALTS[kpi]
    ]
    return {
        **req,  # untouched canonical fields: target_id, kpi_type, comparator, unit, new_value, baseline_value...
        "target_name": target_name,
        "comparator_symbol": COMPARATOR_SYMBOL[req["comparator"]],
        "conversions": conversions,  # same values, precomputed in every accepted alternative unit (incl. the canonical one)
    }


def main():
    rng = random.Random(SEED)

    scenarios = json.load(open(SCENARIOS_PATH))
    services_by_id = {s["service_id"]: s for s in json.load(open(SERVICES_PATH))["application_context"]["services"]}
    flows_by_id = {f["flow_id"]: f for f in json.load(open(FLOWS_PATH))["application_context"]["flows"]}

    selected = stratified_sample(scenarios, N_TOTAL, rng)
    selected.sort(key=lambda s: s["id"])

    out = [
        {**s, "requirements": [build_requirement(r, services_by_id, flows_by_id) for r in s["requirements"]]}
        for s in selected
    ]
    with open(OUT_PATH, "w") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)

    strat_counts = defaultdict(int)
    for s in selected:
        strat_counts[stratum_key(s)] += 1
    print(f"Selected {len(selected)} scenarios.")
    print("Strata (decision, n_requirements) counts:")
    for k in sorted(strat_counts):
        print(f"  {k}: {strat_counts[k]}")
    print(f"Wrote {OUT_PATH}")


if __name__ == "__main__":
    main()

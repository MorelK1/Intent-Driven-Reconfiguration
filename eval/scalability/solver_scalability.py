"""Scalability probe: does decision_engine_cp_sat's solve time stay small as
the INFRASTRUCTURE grows (20/50/100/250 candidate nodes)?

Also measures MUS diagnosis time (diagnose_infeasibility, the real function
from infeasibility_diagnosis.py) separately from placement-solve time on
every scenario that comes back INFEASIBLE, so the two costs are never
conflated into one number.

No LLM involved at all: this reuses the real ARVR app (5 services, 2 flows,
eval/system_model/) and the real ground-truth requirement sets from
eval/benchmark/scenarios.json, fed directly to the CP-SAT constraint
builders (same functions decision_engine_cp_sat_node uses) -- exactly like
eval/run_reference_decision.py does for the reference labels, minus the
objective-irrelevant parts. Only the INFRASTRUCTURE is synthetic; the
question under test is purely "how does the solver's time scale with the
number of candidate nodes", isolated from extraction.

Topology: the real 9-node CORE (load_nodes()/load_links() -- the same
candidate set and real, background-load-adjusted capacities and real
pairwise links the production pipeline uses; N9-N11/N13-N15 are excluded
exactly as loader.py's own _EXCLUDED_HOST_NODES already does, since those 6
iot nodes host OTHER applications and are not general offloading hosts --
see loader.py's comment) plus a growing POOL of additional edge/cloud
candidate nodes. Each new pool node attaches to POOL_ATTACH_K=3 nodes
chosen uniformly at random among ALL nodes already in the graph (the 9-node
core plus every pool node added so far) -- not to a single fixed hub. A
single-hub star was tried first and discarded: every pool node was then
always >=2 hops from any other pool node and from 8 of the 9 core nodes
(only the hub itself was 1 hop away), which put a topology-imposed floor on
any flow-latency requirement spanning the fixed-placement services (C1@N12,
C5@N8) that NO amount of added nodes could ever lower -- it made
infeasibility-by-latency structurally independent of N, which is the wrong
thing to be measuring here (see git history / session notes). Multi-point
attachment lets the graph's effective diameter actually shrink as nodes are
added, the way a real densifying continuum would, instead of flattening
out behind one gatekeeper node. A uniformly-random (non-hub, non-local)
graph was also tried and discarded for the opposite reason: it scatters
nodes far apart and makes the flow-latency bound unsatisfiable for almost
ANY placement, which measures "did I build a bad network" rather than
"does the solver scale".

Nesting: the pool is generated ONCE, by a single random.Random(POOL_SEED)
advanced sequentially (never reseeded per N), up to max(NODE_COUNTS) - 9
nodes; each new pool node only ever attaches to nodes that already exist
at the time it is added (core nodes or earlier pool nodes), never to a
later one, so pool_nodes[:k]/pool_links[:k] for any k < max is exactly
what a smaller N would have generated on its own. Each N's infra is
exactly the real 9-node core plus the first N - 9 pool nodes (and their
attachment links). This guarantees strict nesting (the 20-node infra IS
the 50-node infra's first 20 nodes, etc.) so that adding nodes can only add
placement options, never remove one -- infeasibility can only go down or
stay flat as N grows, never up by topology-sampling luck alone (an earlier,
non-nested version re-rolled an independent random topology per N, which
could and did make a larger N spuriously more infeasible than a smaller one
by pure bad luck on the draw -- see git history / session notes).

Pool node capacities (POOL_TIER_RANGES) are not invented: they mirror the
real 15-node infra's edge/cloud tiers, read directly off
eval/system_model/nodes.csv --
  edge (edge_server):  cpu 9-14,  ram 9.9-14.5, mips 5400-11200
  cloud (cloud_server): cpu 28-29, ram 43-48.5,  mips 22800-25100
POOL_TIER_RANGES extends these bands slightly (edge up to 16 vCPU, cloud
24-32) only so a growing pool isn't literally dozens of copies of the same
3-4 distinct capacity values -- still within the same order of magnitude as
the real nodes, not a different regime. Link bandwidth/delay (POOL_LINK_BW/
POOL_LINK_DELAY) likewise stay within the real links.csv's observed range
(100-500 Mbps, 5-20 ms).

Usage (from the project root):
    venv/bin/python3 eval/scalability/solver_scalability.py
Writes eval/scalability/eval_outputs/solver_scalability.csv.
"""
import csv
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "eval" / "system_model"))

from ortools.sat.python import cp_model

from agent.model.schemas import Link, Node, Requirement, Service
from agent.utils.csp_constraints_cp_sat import (
    add_capacity_constraints_cp_sat,
    add_fixed_placement_constraints_cp_sat,
    add_latency_constraints_cp_sat,
)
from agent.utils.infeasibility_diagnosis import diagnose_infeasibility
from loader import load_flows, load_links, load_nodes, load_services

KPI_REMAP = {"e2e_latency": "latency"}
N_SCENARIOS = 500  # all synthetic scenarios (eval/benchmark/scenarios.json), no sampling
NODE_COUNTS = [20, 50, 100, 250]
POOL_SEED = 0
SOLVE_TIME_LIMIT_S = 30.0
OUT_DIR = Path(__file__).parent / "eval_outputs"

POOL_ATTACH_K = 3  # each new pool node links to this many already-existing nodes (core or earlier pool), picked uniformly at random -- not a single hub (see module docstring)
POOL_TIER_RANGES = {
    "edge": {"cpu": (9, 16), "ram": (9.9, 16), "mips": (5400, 11200)},
    "cloud": {"cpu": (24, 32), "ram": (40, 50), "mips": (20000, 26000)},
}
POOL_LINK_BW = (100, 500)
POOL_LINK_DELAY = (5.0, 20.0)


def real_core() -> tuple[dict[str, Node], list[Link]]:
    """The real 9 candidate nodes (load_nodes() already excludes N9-N11/
    N13-N15, the 6 iot nodes hosting other applications -- see module
    docstring) and every real link among them (links.csv happens to connect
    all 9 pairwise, i.e. a complete graph)."""
    nodes = load_nodes()
    links = [l for l in load_links() if l.source_node in nodes and l.target_node in nodes]
    return nodes, links


def build_pool(n_pool_total: int, seed: int, core_node_ids: list[str]) -> tuple[list[Node], list[list[Link]]]:
    """Generates the pool ONCE, sequentially, up to n_pool_total nodes --
    never reseeded per infra size, so pool_nodes[:k]/pool_links[:k] for any
    k < n_pool_total is exactly what a smaller N would have gotten too
    (nesting, see module docstring). Each new node attaches to
    POOL_ATTACH_K nodes picked uniformly at random among ALL nodes already
    in the graph at that point (core + earlier pool nodes only, never a
    later one -- required for nesting). Returns pool_links as one list of
    links PER node (not flattened) so infra_for can slice by node count."""
    rng = random.Random(seed)
    nodes: list[Node] = []
    links_per_node: list[list[Link]] = []
    existing_ids = list(core_node_ids)
    for i in range(n_pool_total):
        tier = "cloud" if i % 5 == 0 else "edge"  # ~20% cloud, 80% edge in the pool
        r = POOL_TIER_RANGES[tier]
        nid = f"P{i}"
        nodes.append(Node(node_id=nid, node_name=nid, tier=tier, node_type=f"{tier}_pool",
                           cpu_cores=round(rng.uniform(*r["cpu"]), 1), ram_gb=round(rng.uniform(*r["ram"]), 2),
                           storage_gb=100, mips=round(rng.uniform(*r["mips"]), 1)))
        targets = rng.sample(existing_ids, min(POOL_ATTACH_K, len(existing_ids)))
        node_links = [
            Link(link_id=f"L-{t}-{nid}", source_node=t, target_node=nid, link_type="direct",
                 bandwidth_mbps=round(rng.uniform(*POOL_LINK_BW)),
                 propagation_delay_ms=round(rng.uniform(*POOL_LINK_DELAY), 2),
                 packet_loss_rate=0.0, reliability=1.0)
            for t in targets
        ]
        links_per_node.append(node_links)
        existing_ids.append(nid)
    return nodes, links_per_node


def infra_for(n_total: int, core_nodes, core_links, pool_nodes, pool_links_per_node) -> tuple[dict[str, Node], list[Link]]:
    n_pool = max(0, n_total - len(core_nodes))
    nodes = dict(core_nodes)
    nodes.update({n.node_id: n for n in pool_nodes[:n_pool]})
    links = list(core_links)
    for node_links in pool_links_per_node[:n_pool]:
        links.extend(node_links)
    return nodes, links


def scenario_requirements(scenario: dict) -> list[Requirement]:
    reqs = []
    for i, r in enumerate(scenario["requirements"]):
        kpi = KPI_REMAP.get(r["kpi_type"], r["kpi_type"])
        reqs.append(Requirement(
            kpi_type=kpi, comparator=r["comparator"], target_value=r["new_value"], unit=r["unit"],
            target_type=r["target_type"], target_id=r["target_id"], source_span="", requirement_id=f"gt-{i}",
        ))
    return reqs


def solve_once(
    services: dict[str, Service], nodes: dict[str, Node], links: list[Link],
    flows, requirements: list[Requirement],
) -> tuple[str, float]:
    """Same model as decision_engine_cp_sat_node: assignment + capacity +
    latency + fixed-placement constraints, minimize disruption. Only the
    DecisionResult packaging is skipped -- irrelevant to timing."""
    service_ids = list(services.keys())
    node_ids = list(nodes.keys())
    model = cp_model.CpModel()
    x = {s: {n: model.NewBoolVar(f"x_{s}_{n}") for n in node_ids} for s in service_ids}
    for s in service_ids:
        model.Add(sum(x[s][n] for n in node_ids) == 1)
    add_capacity_constraints_cp_sat(model, x, nodes, services, requirements)
    add_latency_constraints_cp_sat(model, x, flows, services, links, requirements, node_ids, nodes)
    add_fixed_placement_constraints_cp_sat(model, x, services)
    disruption = sum(1 - x[s][services[s].current_node] for s in service_ids)
    model.Minimize(disruption)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = SOLVE_TIME_LIMIT_S
    start = time.perf_counter()
    status = solver.Solve(model)
    elapsed = time.perf_counter() - start
    return solver.StatusName(status), elapsed


def main():
    with open(ROOT / "eval" / "benchmark" / "scenarios.json") as f:
        scenarios = json.load(f)
    rng = random.Random(0)
    sample_scenarios = rng.sample(scenarios, N_SCENARIOS)
    flows_real = load_flows()
    services = load_services()  # real current_node (N12/N4/N6/N4/N8), reused unchanged for every N

    core_nodes, core_links = real_core()
    max_pool = max(NODE_COUNTS) - len(core_nodes)
    pool_nodes, pool_links = build_pool(max_pool, seed=POOL_SEED, core_node_ids=list(core_nodes.keys()))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / "solver_scalability.csv"
    rows = []

    print(f"{'N nodes':>8} {'mean s':>9} {'median s':>10} {'max s':>8} {'MUS mean s':>11} {'statuses':>24}")
    for n_nodes in NODE_COUNTS:
        nodes, links = infra_for(n_nodes, core_nodes, core_links, pool_nodes, pool_links)

        times, mus_times, statuses = [], [], {}
        for scenario in sample_scenarios:
            reqs = scenario_requirements(scenario)
            status, elapsed = solve_once(services, nodes, links, flows_real, reqs)
            times.append(elapsed)
            statuses[status] = statuses.get(status, 0) + 1

            mus_elapsed = None
            if status == "INFEASIBLE":
                mus_start = time.perf_counter()
                diagnose_infeasibility(reqs, services, nodes, links, flows_real)
                mus_elapsed = time.perf_counter() - mus_start
                mus_times.append(mus_elapsed)

            rows.append({
                "n_nodes": n_nodes, "scenario_id": scenario["id"], "status": status,
                "elapsed_s": elapsed, "mus_time_s": mus_elapsed,
            })
        times.sort()
        mean_t = sum(times) / len(times)
        median_t = times[len(times) // 2]
        mus_mean = sum(mus_times) / len(mus_times) if mus_times else float("nan")
        print(f"{n_nodes:>8} {mean_t:>9.4f} {median_t:>10.4f} {max(times):>8.4f} {mus_mean:>11.4f} {str(statuses):>24}")

    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["n_nodes", "scenario_id", "status", "elapsed_s", "mus_time_s"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Saved: {out_path}")


if __name__ == "__main__":
    main()

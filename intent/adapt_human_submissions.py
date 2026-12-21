"""Adapts the real site export ({"meta", "answers": [...]} with fields
text/participant/skipped/comment) into the flat list of
{scenario_id, intent_text, writer_id, unclear, unclear_reason, variant_id}
records that derive_mentions_from_submission.py expects -- kept as a
separate, one-off step rather than changing that script's contract, since
it was written against a planned export shape that turned out to differ in
field names only (not in substance).

variant_id: each submission here is one writer's single write-up of one
scenario (no duplicate scenario_id across this file), so the writer's own
participant code doubles as a stable variant_id -- there is nothing else to
disambiguate multiple variants by, unlike the synthetic corpus.

Usage (from the project root):
    venv/bin/python3 intent/adapt_human_submissions.py intent/human_intents_2026-12-03.json
"""
import json
import sys
from pathlib import Path

OUT_PATH = Path(__file__).parent / "human_submissions_adapted.json"


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: adapt_human_submissions.py <export.json>")
    data = json.load(open(sys.argv[1]))
    answers = data["answers"]

    adapted = [{
        "scenario_id": a["scenario_id"],
        "intent_text": a["text"],
        "writer_id": a["participant"],
        "variant_id": a["participant"],
        "unclear": bool(a.get("skipped")),
        "unclear_reason": a.get("comment") or None,
    } for a in answers]

    json.dump(adapted, open(OUT_PATH, "w"), indent=2, ensure_ascii=False)
    print(f"{len(adapted)} submissions adapted -> {OUT_PATH}")


if __name__ == "__main__":
    main()

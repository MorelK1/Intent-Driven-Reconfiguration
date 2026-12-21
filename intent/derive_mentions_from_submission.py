"""Derives `mentions`/`baseline_mentions` for human-written intents by
searching each submission's raw text for the literal value+unit of every
requirement on its card (known from intent/human_scenarios.json) -- the
mirror image of intent/intent_store.py's check_value/check_form, which goes
metadata-to-text instead of text-to-metadata.

level/designation is only ever computed, never self-reported: id present ->
level 1, official name present (no id) -> level 2, neither -> level is left
null and the mention is queued in human_manual_review.json for a human pass
-- 3 vs 4 needs semantic judgement (see intent/SKILL.md's own ARVR-000002
case: even an expert author got this wrong once).

A submission flagged "unclear" by its writer carries no scoreable intent --
routed to human_unclear_queue.json, never into the main output. A
requirement whose value can't be found in the text at all is an extraction
failure (the site's linter should have caught this before submission) --
routed to human_extraction_failures.json rather than silently dropped.

Usage (from the project root):
    venv/bin/python3 intent/derive_mentions_from_submission.py <submissions.json>
"""
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from intent_store import W_VOCAB, word_tokens, words_to_decimal  # noqa: E402

SCENARIOS_PATH = Path(__file__).parent / "human_scenarios.json"
OUT_INTENTS_PATH = Path(__file__).parent / "intents_human.json"
OUT_REVIEW_PATH = Path(__file__).parent / "human_manual_review.json"
OUT_UNCLEAR_PATH = Path(__file__).parent / "human_unclear_queue.json"
OUT_FAILURES_PATH = Path(__file__).parent / "human_extraction_failures.json"

UNIT_SYNONYMS = {
    "vCPU": ["vcpu", "vcpus", "virtual cpu", "virtual cpus", "core virtuel", "cores virtuels", "cpu", "cpus"],
    "millicores": ["millicore", "millicores", "milicore", "milicores", "mcpu", "mcpus"],
    "GB": ["gb", "gigabyte", "gigabytes"],
    "MB": ["mb", "megabyte", "megabytes"],
    "ms": ["ms", "millisecond", "milliseconds"],
    "seconds": ["s", "sec", "secs", "second", "seconds"],
}
# how far past the number a shared/distributive unit may still sit, e.g.
# "504 and 472 milliseconds" -- the unit isn't adjacent to "504" at all.
WINDOW_CHARS = 40


def number_variants(value_str):
    d = Decimal(value_str)
    variants = {value_str, format(d, "f")}
    if d == d.to_integral_value():
        variants.add(str(int(d)))
    return variants


def find_digit_match(text, value_str, unit_label):
    text_lower = text.lower()
    synonyms = UNIT_SYNONYMS[unit_label]
    for num in number_variants(value_str):
        num_pat = re.escape(num)
        for syn in synonyms:
            m = re.search(rf"(?<![\d.]){num_pat}(?!\.?\d)\s*{re.escape(syn)}s?\b", text_lower, re.IGNORECASE)
            if m:
                return text[m.start():m.end()]
        m_num = re.search(rf"(?<![\d.]){num_pat}(?!\.?\d)", text_lower)
        if m_num:
            tail = text_lower[m_num.end():m_num.end() + WINDOW_CHARS]
            for syn in synonyms:
                if re.search(rf"\b{re.escape(syn)}s?\b", tail, re.IGNORECASE):
                    return text[m_num.start():m_num.end() + WINDOW_CHARS]
    return None


def find_words_match(text, value_str):
    """Scans every maximal run of number-vocabulary tokens in the raw text
    and converts each with words_to_decimal -- mirrors intent_store.py's own
    number_words_in_form, just searching the whole text instead of one
    declared written_form."""
    target = Decimal(value_str)
    tokens = word_tokens(text)
    runs, cur = [], []
    for t in tokens + [None]:
        if t is not None and t in W_VOCAB:
            cur.append(t)
        else:
            if cur:
                runs.append(cur)
            cur = []
    for run in runs:
        try:
            if words_to_decimal(run) == target:
                return " ".join(run)
        except ValueError:
            continue
    return None


def match_requirement(text, req, baseline=False):
    """Tries every accepted unit for this requirement, digit form first
    then words form. Returns (written_value, written_unit, written_form,
    number_in_words) or None if nothing matched."""
    key = "current_value" if baseline else "new_value"
    for conv in req["conversions"]:
        value_str, unit_label = conv[key], conv["unit"]
        form = find_digit_match(text, value_str, unit_label)
        if form:
            return value_str, unit_label, form, False
        form = find_words_match(text, value_str)
        if form:
            return value_str, unit_label, form, True
    return None


def classify_designation(text, req):
    target_id, target_name = req["target_id"], req["target_name"]
    id_present = re.search(rf"(?<![A-Za-z0-9]){re.escape(target_id)}(?![A-Za-z0-9])", text, re.IGNORECASE) is not None
    name_present = target_name.lower() in text.lower()
    if id_present:
        return ("id+name" if name_present else "id"), 1
    if name_present:
        return "name", 2
    return None, None  # 3 vs 4 -- needs a human pass


def process_submission(sub, scenarios_by_id, review_queue, failures):
    scenario = scenarios_by_id[sub["scenario_id"]]
    text = sub["intent_text"]

    mentions, baseline_mentions = [], []
    for req in scenario["requirements"]:
        match = match_requirement(text, req)
        if match is None:
            failures.append({"scenario_id": sub["scenario_id"], "writer_id": sub["writer_id"],
                              "target_id": req["target_id"], "reason": "value not found in submitted text"})
            continue
        written_value, written_unit, written_form, number_in_words = match
        designation, level = classify_designation(text, req)
        mention = {
            "target_id": req["target_id"], "kpi_type": req["kpi_type"], "comparator": req["comparator"],
            "written_value": written_value, "written_unit": written_unit, "written_form": written_form,
            "designation": designation, "level": level,
        }
        if number_in_words:
            mention["number_in_words"] = True
        if level is None:
            review_queue.append({"scenario_id": sub["scenario_id"], "writer_id": sub["writer_id"],
                                  "target_id": req["target_id"], "intent_text": text})
        mentions.append(mention)

        baseline_match = match_requirement(text, req, baseline=True)
        if baseline_match:
            bv, bu, bf, biw = baseline_match
            bm = {"target_id": req["target_id"], "kpi_type": req["kpi_type"],
                  "written_value": bv, "written_unit": bu, "written_form": bf}
            if biw:
                bm["number_in_words"] = True
            baseline_mentions.append(bm)

    return {
        "scenario_id": sub["scenario_id"],
        "intent": text,
        "review_status": "human_written",
        "variant_id": sub["variant_id"],
        "writer_id": sub["writer_id"],
        "plan": None,
        "mentions": mentions,
        "baseline_mentions": baseline_mentions,
        "n_words": len(text.split()),
    }


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: derive_mentions_from_submission.py <submissions.json>")
    submissions = json.load(open(sys.argv[1]))
    scenarios_by_id = {s["id"]: s for s in json.load(open(SCENARIOS_PATH))}

    records, unclear, review_queue, failures = [], [], [], []
    for sub in submissions:
        if sub.get("unclear"):
            unclear.append({"scenario_id": sub["scenario_id"], "writer_id": sub["writer_id"],
                             "reason": sub.get("unclear_reason")})
            continue
        records.append(process_submission(sub, scenarios_by_id, review_queue, failures))

    json.dump(records, open(OUT_INTENTS_PATH, "w"), indent=2, ensure_ascii=False)
    json.dump(unclear, open(OUT_UNCLEAR_PATH, "w"), indent=2, ensure_ascii=False)
    json.dump(review_queue, open(OUT_REVIEW_PATH, "w"), indent=2, ensure_ascii=False)
    json.dump(failures, open(OUT_FAILURES_PATH, "w"), indent=2, ensure_ascii=False)

    n_mentions = sum(len(r["mentions"]) for r in records)
    n_level_known = sum(1 for r in records for m in r["mentions"] if m["level"] is not None)
    print(f"{len(records)} soumissions traitees ({len(unclear)} 'unclear' mises de cote).")
    print(f"{n_mentions} mentions derivees, {n_level_known} classees automatiquement (niveau 1/2), "
          f"{len(review_queue)} a trancher a la main (niveau 3/4).")
    print(f"{len(failures)} echecs d'extraction (valeur non retrouvee dans le texte).")
    print(f"Ecrit : {OUT_INTENTS_PATH}, {OUT_REVIEW_PATH}, {OUT_UNCLEAR_PATH}, {OUT_FAILURES_PATH}")


if __name__ == "__main__":
    main()

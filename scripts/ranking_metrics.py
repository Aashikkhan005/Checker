"""Offline metrics for independently judged queries; no application/model imports."""

from math import log2


def _validate(ranked_ids, relevance, k):
    if type(k) is not int or k < 1:
        raise ValueError("k must be a positive integer")
    if len(set(ranked_ids)) != len(ranked_ids):
        raise ValueError("duplicate ranked IDs")
    if any(type(grade) is not int or grade not in (0, 1, 2) for grade in relevance.values()):
        raise ValueError("relevance grades must be integers 0, 1 or 2")
    if set(ranked_ids) - relevance.keys():
        raise ValueError("unjudged ranked IDs; never infer relevance zero")


def precision_at_k(ranked_ids, relevance, k):
    """Grade 2 is directly useful; fixed K denominator penalizes unfilled slots."""
    _validate(ranked_ids, relevance, k)
    if not relevance:
        return None
    return sum(relevance[item] == 2 for item in ranked_ids[:k]) / k


def ndcg_at_k(ranked_ids, relevance, k):
    """Exponential gains; ideal ordering uses the entire supplied judged universe."""
    _validate(ranked_ids, relevance, k)

    def dcg(grades):
        return sum((2**grade - 1) / log2(rank + 2) for rank, grade in enumerate(grades))

    ideal = dcg(sorted(relevance.values(), reverse=True)[:k])
    if ideal == 0:
        return None
    return dcg([relevance[item] for item in ranked_ids[:k]]) / ideal


def evaluate_query(ranked_ids, universe_ids, judgments, k):
    """Fail closed on incomplete/unsupported gold data; do not compact ranked lists.

    judgments maps scheme IDs to independently collected records (see protocol).
    Caller supplies a frozen universe, not just the returned top-K candidates.
    """
    _validate(ranked_ids, dict.fromkeys(ranked_ids, 0), k)
    universe = set(universe_ids)
    if len(universe) != len(universe_ids):
        raise ValueError("duplicate universe IDs")
    if set(ranked_ids) - universe:
        raise ValueError("ranking outside frozen universe")
    reasons = []
    if not universe:
        reasons.append("empty_universe")
    if set(judgments) != universe:
        reasons.append("incomplete_or_mismatched_judgments")
    for item in sorted(universe):
        record = judgments.get(item, {})
        if record.get("review_status") != "reviewed":
            reasons.append(f"{item}:pending_or_unreviewed")
        if record.get("label_origin") != "independent_human_review":
            reasons.append(f"{item}:non_independent_labels")
        if record.get("facts_supported") is not True:
            reasons.append(f"{item}:unsupported_or_unaudited_facts")
        if record.get("eligibility") not in ("eligible", "ineligible"):
            reasons.append(f"{item}:uncertain_eligibility")
        if any(not record.get(key) for key in ("source_url", "source_date", "evidence", "reviewer", "need_rationale")):
            reasons.append(f"{item}:missing_provenance")
        grade = record.get("relevance")
        if type(grade) is not int or grade not in (0, 1, 2):
            reasons.append(f"{item}:missing_or_invalid_relevance")
        if record.get("eligibility") == "ineligible" and grade != 0:
            reasons.append(f"{item}:ineligible_with_positive_relevance")
    if reasons:
        return {"precision_at_k": None, "ndcg_at_k": None, "exclusions": reasons}
    relevance = {item: judgments[item]["relevance"] for item in universe}
    return {
        "precision_at_k": precision_at_k(ranked_ids, relevance, k),
        "ndcg_at_k": ndcg_at_k(ranked_ids, relevance, k),
        "exclusions": [],
    }


def validate_holdouts(citizen_groups, scheme_groups):
    """Validate family-ID manifests independently, before constructing pair grids."""
    for label, groups in (("citizen", citizen_groups), ("scheme", scheme_groups)):
        if set(groups) != {"train", "development", "test"}:
            raise ValueError(f"{label}: require train/development/test")
        seen: set[str] = set()
        for partition, ids in groups.items():
            if not ids or len(ids) != len(set(ids)) or seen.intersection(ids):
                raise ValueError(f"{label}: empty, duplicate or overlapping {partition} groups")
            seen.update(ids)

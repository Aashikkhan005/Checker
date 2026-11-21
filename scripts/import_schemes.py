"""Import MyScheme dataset (CSV) into schemes.json.

Usage:
python3 scripts/import_schemes.py --input data/raw/myscheme.csv --output data/schemes.json [--dry-run]
"""

import argparse
import ast
import html
import json
from datetime import date

import pandas as pd


def is_missing(v):
    return v is None or (isinstance(v, float) and pd.isna(v))


def to_list(v):
    if is_missing(v):
        return []
    if isinstance(v, list):
        return v
    s = str(v).strip()
    if not s or s in ("[]", "null", "None"):
        return []
    try:
        out = ast.literal_eval(s)
        return list(out) if isinstance(out, (list, tuple)) else [str(out)]
    except Exception:
        return [x.strip().strip("\"'") for x in s.strip("[]").split(",") if x.strip()]


def to_int(v):
    if is_missing(v):
        return None
    try:
        return int(float(str(v).replace(",", "")))
    except ValueError:
        return None


def to_bool(v):
    return str(v).strip().lower() in ("true", "1", "yes")


def clean(v):
    if is_missing(v):
        return None
    text = str(v)
    for _ in range(3):  # some source text is double-encoded
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    return text.strip()


def for_individuals(btype):
    if not btype:
        return True
    t = btype.lower()
    return any(k in t for k in ("individual", "family", "all", "artist", "self help"))


def convert(row):
    age_min = to_int(row.get("eligibility_age_min"))
    age_max = to_int(row.get("eligibility_age_max"))
    income = to_int(row.get("eligibility_income_max"))
    gender = (clean(row.get("eligibility_gender")) or "all").lower()
    states = to_list(row.get("eligibility_state")) or ["All"]
    castes = to_list(row.get("eligibility_caste"))
    text = clean(row.get("eligibility_text"))
    has_rule = (
        age_min is not None
        or age_max is not None
        or income is not None
        or bool(castes)
        or gender != "all"
        or to_bool(row.get("eligibility_disability"))
        or to_bool(row.get("eligibility_bpl"))
    )
    return {
        "id": clean(row.get("slug")),
        "name": clean(row.get("name")),
        "description": clean(row.get("description")),
        "ministry": clean(row.get("ministry")),
        "department": clean(row.get("department")),
        "level_or_state": clean(row.get("state")),
        "category": clean(row.get("category")),
        "beneficiary_type": clean(row.get("beneficiary_type")),
        "benefits": clean(row.get("benefits")),
        "eligibility_text": text,
        "documents": clean(row.get("documents_required")),
        "application_process": clean(row.get("application_process")),
        "official_url": clean(row.get("official_url")),
        "apply_url": clean(row.get("apply_url")),
        "min_age": age_min,
        "max_age": age_max,
        "max_income": income,
        "gender": gender,
        "categories": castes,
        "states": states,
        "residence": clean(row.get("eligibility_residence")) or "both",
        "disability_required": to_bool(row.get("eligibility_disability")),
        "bpl_required": to_bool(row.get("eligibility_bpl")),
        "has_parsed_rule": has_rule,
        "for_individuals": for_individuals(clean(row.get("beneficiary_type"))),
        "education_related": "education & learning" in (clean(row.get("category")) or "").lower(),
        "verified": False,
        "needs_review": (text is None) or (not has_rule),
        "source": "myscheme.gov.in via Hugging Face siva0072/indian-government-schemes-2025",
        "scraped_at": clean(row.get("scraped_at")),
        "imported_at": date.today().isoformat(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", default="data/schemes.json")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    df = pd.read_csv(a.input)
    schemes, seen = [], set()
    for _, r in df.iterrows():
        s = convert(r.to_dict())
        if not s["name"] or not s["official_url"] or s["official_url"] in seen:
            continue
        seen.add(s["official_url"])
        schemes.append(s)

    import glob

    existing = {x["id"] for x in schemes}
    for path in sorted(glob.glob("data/curated/*.json")):
        with open(path, encoding="utf-8") as fh:
            for item in json.load(fh):
                if item["id"] not in existing and item.get("official_url"):
                    schemes.append(item)
                    existing.add(item["id"])

    print(
        f"Rows read: {len(df)} | imported: {len(schemes)} | "
        f"with at least one parsed rule: {sum(s['has_parsed_rule'] for s in schemes)} | "
        f"needs review: {sum(s['needs_review'] for s in schemes)}"
    )

    if not a.dry_run:
        with open(a.output, "w", encoding="utf-8") as f:
            json.dump(schemes, f, ensure_ascii=False, indent=2)
        print("Saved", a.output)


if __name__ == "__main__":
    main()

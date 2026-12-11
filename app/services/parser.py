"""Natural language entity extraction service for citizen queries.

Extracts structured demographic and socio-economic attributes from unstructured
text using robust regular expressions, strict word boundaries, and phonetic/contextual
heuristics. Detects missing fields to prompt the user for clarification.
"""

from __future__ import annotations

import re

from app.models import TN_COMMUNITY_TO_CENTRAL, UserProfile

# Comprehensive mapping of Indian States and Union Territories (and common abbreviations)
INDIAN_STATES: dict[str, str] = {
    "andhra pradesh": "Andhra Pradesh",
    "arunachal pradesh": "Arunachal Pradesh",
    "assam": "Assam",
    "bihar": "Bihar",
    "chhattisgarh": "Chhattisgarh",
    "goa": "Goa",
    "gujarat": "Gujarat",
    "haryana": "Haryana",
    "himachal pradesh": "Himachal Pradesh",
    "jharkhand": "Jharkhand",
    "karnataka": "Karnataka",
    "kerala": "Kerala",
    "madhya pradesh": "Madhya Pradesh",
    "maharashtra": "Maharashtra",
    "manipur": "Manipur",
    "meghalaya": "Meghalaya",
    "mizoram": "Mizoram",
    "nagaland": "Nagaland",
    "odisha": "Odisha",
    "orissa": "Odisha",
    "punjab": "Punjab",
    "rajasthan": "Rajasthan",
    "sikkim": "Sikkim",
    "tamil nadu": "Tamil Nadu",
    "tamilnadu": "Tamil Nadu",
    "telangana": "Telangana",
    "tripura": "Tripura",
    "uttar pradesh": "Uttar Pradesh",
    "uttarakhand": "Uttarakhand",
    "west bengal": "West Bengal",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "jammu and kashmir": "Jammu and Kashmir",
    "jammu & kashmir": "Jammu and Kashmir",
    "ladakh": "Ladakh",
    "puducherry": "Puducherry",
    "pondicherry": "Puducherry",
    "chandigarh": "Chandigarh",
}

# Standalone state abbreviations that require strict word boundaries
STATE_ABBREVIATIONS: dict[str, str] = {
    "up": "Uttar Pradesh",
    "mp": "Madhya Pradesh",
    "wb": "West Bengal",
    "j&k": "Jammu and Kashmir",
    "hp": "Himachal Pradesh",
    "ap": "Andhra Pradesh",
}


def parse_age(text: str) -> int | None:
    """Extract age in years from input text.

    Supports:
        - "22 years", "22 yrs", "22 yr", "22 years old", "22-year-old", "22yo", "22 y/o"
        - "age 22", "age: 22", "age is 22", "aged 22", "age-22"
        - "I am 22", "i'm 22"

    Args:
        text: User input string.

    Returns:
        Integer age if found and within 5-120 range, else None.
    """
    clean_text = (text or "").lower()
    patterns = [
        # Hyphenated or suffixed: "22-year-old", "22 years old", "22 yrs", "22yo"
        r"\b(\d{1,3})\s*(?:-|–)?\s*(?:years?\s*old|years?|yrs?|yr|yo|y/o)\b",
        # Prefix forms: "age 22", "age: 22", "age is 22", "aged 22", "age-22"
        r"\bage[d]?\s*[:=-]?\s*(\d{1,3})\b",
        # Declarative forms: "i am 22", "i'm 22"
        r"\b(?:i\s*am|i'm)\s+(\d{1,3})\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, clean_text, re.IGNORECASE)
        if match:
            age = int(match.group(1))
            if 5 <= age <= 120:
                return age
    return None


def parse_income(text: str) -> int | None:
    """Extract annual household income in INR from input text.

    Supports:
        - Lakhs: "2 lakh", "2.5 lakh", "2.5 lakhs", "1.8 lac", "2 lacs"
        - LPA: "income 3 LPA", "3 LPA", "3.5 lpa"
        - Thousands: "50k", "50 k", "75 thousand"
        - Formatted currency: "Rs 2,00,000", "rs. 2,00,000", "₹2,00,000", "INR 2,00,000"
        - Raw numbers: "200000", "250000"

    Args:
        text: User input string.

    Returns:
        Annual income in INR as an integer, or None if undetected.
    """
    clean_text = (text or "").lower()

    # 1. LPA (Lakhs Per Annum): "income 3 LPA", "3.5 lpa"
    match_lpa = re.search(r"(\d+(?:\.\d+)?)\s*lpa\b", clean_text, re.IGNORECASE)
    if match_lpa:
        return int(float(match_lpa.group(1)) * 100_000)

    # 2. Lakhs / Lacs: "2 lakh", "2.5 lakh", "1.8 lac"
    match_lakh = re.search(r"(\d+(?:\.\d+)?)\s*(?:lakhs?|lacs?|lac|\bl\b)", clean_text, re.IGNORECASE)
    if match_lakh:
        return int(float(match_lakh.group(1)) * 100_000)

    # 3. Crores / Cr: "1 crore", "1.2 cr"
    match_cr = re.search(r"(\d+(?:\.\d+)?)\s*(?:crores?|cr)\b", clean_text, re.IGNORECASE)
    if match_cr:
        return int(float(match_cr.group(1)) * 10_000_000)

    # 4. Thousands / k: "50k", "50 thousand"
    match_k = re.search(r"(\d+(?:\.\d+)?)\s*(?:k|thousands?)\b", clean_text, re.IGNORECASE)
    if match_k:
        return int(float(match_k.group(1)) * 1_000)

    # 5. Prefixed currency: "Rs 2,00,000", "₹2,00,000", "inr 200000"
    match_currency = re.search(
        r"(?:rs\.?|inr|₹|income(?:\s*(?:is|of|:|=))?)\s*[:=-]?\s*(\d{1,3}(?:,\d{2,3})+|\d{4,9})\b",
        clean_text,
        re.IGNORECASE,
    )
    if match_currency:
        cleaned = match_currency.group(1).replace(",", "")
        try:
            return int(cleaned)
        except ValueError:
            pass

    # 6. Standalone comma-formatted number: "2,00,000" or 5-8 digit raw integer: "200000"
    match_raw_comma = re.search(r"\b(\d{1,3}(?:,\d{2,3})+)\b", clean_text)
    if match_raw_comma:
        return int(match_raw_comma.group(1).replace(",", ""))

    match_raw_digits = re.search(r"\b(\d{5,8})\b", clean_text)
    if match_raw_digits:
        return int(match_raw_digits.group(1))

    return None


def parse_community(text: str) -> str | None:
    """Extract Tamil Nadu specific community using strict word boundaries.

    Ensures short acronyms like 'BC', 'OC', 'SC', 'ST' do not match inside words:
        - 'BC' does NOT match 'bcom', 'bca', 'because', 'btech', 'abc', 'bcg'
        - 'OC' does NOT match 'october', 'o'clock', 'doc'
        - 'SC' does NOT match 'scholarship', 'scheme', 'school', 'science'
        - 'ST' does NOT match 'student', 'studying', 'state', 'start'

    Args:
        text: User input string.

    Returns:
        One of 'OC', 'BC', 'BCM', 'MBC/DNC', 'SC', 'SC(A) Arunthathiyar', 'ST', or None.
    """
    clean_text = (text or "").lower()

    # 1. SC(A) Arunthathiyar (check before SC)
    if re.search(
        r"\b(sc\s*\(a\)|sc\(a\)|sca|arunthathiyar(?:s)?|sc\s+arunthathiyar)\b",
        clean_text,
        re.IGNORECASE,
    ):
        return "SC(A) Arunthathiyar"

    # 2. MBC / DNC
    if re.search(
        r"\b(mbc\s*[-/]\s*dnc|mbc|dnc|most\s+backward\s+class(?:es)?|denotified\s+communit(?:y|ies)?)\b",
        clean_text,
        re.IGNORECASE,
    ):
        return "MBC/DNC"

    # 3. BCM (Backward Class Muslim - check before BC)
    if re.search(
        r"\b(bcm|backward\s+class\s+muslim(?:s)?)\b",
        clean_text,
        re.IGNORECASE,
    ):
        return "BCM"

    # 4. BC (Backward Class) - strict word boundary
    if re.search(r"\b(bc|backward\s+class(?:es)?)\b", clean_text, re.IGNORECASE):
        return "BC"

    # 5. OC (Open Competition)
    if re.search(r"\b(oc|open\s+competition)\b", clean_text, re.IGNORECASE):
        return "OC"

    # 6. SC
    if re.search(r"\b(sc|scheduled\s+caste)\b", clean_text, re.IGNORECASE):
        return "SC"

    # 7. ST
    if re.search(r"\b(st|scheduled\s+tribe)\b", clean_text, re.IGNORECASE):
        return "ST"

    return None


def parse_category(text: str) -> str | None:
    """Extract demographic reservation category using strict word boundaries.

    Ensures that short category tags do not match substrings inside words:
        - "sc" does NOT match "scholarship", "scheme", "school", "science"
        - "st" does NOT match "student", "studying", "state", "start"
        - "gen" does NOT match "generation", "gender"
        - "bc" does NOT match "bcom", "bca", "because"

    Args:
        text: User input string.

    Returns:
        One of 'OBC', 'SC', 'ST', 'EWS', 'Minority', 'GENERAL', or None if undetected.
    """
    clean_text = (text or "").lower()

    if re.search(r"\b(sc\s*\(a\)|sc\(a\)|sca|arunthathiyar(?:s)?)\b", clean_text, re.IGNORECASE):
        return "SC"
    if re.search(
        r"\b(mbc\s*[-/]\s*dnc|mbc|dnc|most\s+backward\s+class(?:es)?|denotified\s+communit(?:y|ies)?)\b",
        clean_text,
        re.IGNORECASE,
    ):
        return "OBC"
    if re.search(r"\b(bcm|backward\s+class\s+muslim(?:s)?)\b", clean_text, re.IGNORECASE):
        return "OBC"
    if re.search(r"\b(bc|backward\s+class(?:es)?)\b", clean_text, re.IGNORECASE):
        return "OBC"
    if re.search(r"\b(obc-ncl|obc|other backward class(?:es)?)\b", clean_text, re.IGNORECASE):
        return "OBC"
    if re.search(r"\b(sc|scheduled caste)\b", clean_text, re.IGNORECASE):
        return "SC"
    if re.search(r"\b(st|scheduled tribe)\b", clean_text, re.IGNORECASE):
        return "ST"
    if re.search(r"\b(ews|economically weaker section)\b", clean_text, re.IGNORECASE):
        return "EWS"
    if re.search(r"\b(minority|minorities|muslim|sikh|christian|jain|buddhist|parsi)\b", clean_text, re.IGNORECASE):
        return "Minority"
    if re.search(
        r"\b(general|gen|unreserved|open category|open quota|open competition|\boc\b|\bur\b)\b",
        clean_text,
        re.IGNORECASE,
    ):
        return "GENERAL"

    return None


def parse_student_status(text: str) -> bool | None:
    """Determine whether the user is an enrolled student or non-student.

    Args:
        text: User input string.

    Returns:
        True if current student status is indicated,
        False if the description indicates non-enrollment,
        None if undetected.
    """
    clean_text = (text or "").lower()

    # Negative assertions take precedence
    negative_pattern = (
        r"\b(not\s+(?:a\s+)?student|non-student|completed\s+(?:my\s+)?(?:studies|graduation|college)|"
        r"graduated|not\s+studying)\b"
    )
    if re.search(negative_pattern, clean_text, re.IGNORECASE):
        return False

    # Positive assertions
    positive_pattern = (
        r"\b(student|studying|college|school|undergrad|undergraduate|postgrad|"
        r"postgraduate|pursuing|matric|enrolled|btech|bsc|bcom|ba|mtech|msc|mba|phd)\b"
    )
    if re.search(positive_pattern, clean_text, re.IGNORECASE):
        return True

    return None


def parse_gender(text: str) -> str | None:
    """Detect gender identity from input text.

    Args:
        text: User input string.

    Returns:
        'FEMALE', 'MALE', 'OTHER', or None if undetected.
    """
    clean_text = (text or "").lower()

    if re.search(r"\b(female|woman|women|girl|daughter|lady)\b", clean_text, re.IGNORECASE):
        return "FEMALE"
    if re.search(r"\b(male|man|men|boy|son|gentleman)\b", clean_text, re.IGNORECASE):
        return "MALE"
    if re.search(r"\b(transgender|trans|non-binary|queer|other gender)\b", clean_text, re.IGNORECASE):
        return "OTHER"
    return None


def parse_state(text: str) -> str | None:
    """Detect Indian State or Union Territory from input text.

    Args:
        text: User input string.

    Returns:
        Standardized Title-Cased State name, or None if undetected.
    """
    clean_text = (text or "").lower()

    # 1. Full state and UT names (longer matches checked first)
    for state_key, canonical_name in sorted(INDIAN_STATES.items(), key=lambda x: len(x[0]), reverse=True):
        if re.search(rf"\b{re.escape(state_key)}\b", clean_text, re.IGNORECASE):
            return canonical_name

    # 2. Strict abbreviations (e.g., UP, MP, WB)
    for abbr, canonical_name in STATE_ABBREVIATIONS.items():
        if re.search(rf"\b{re.escape(abbr)}\b", clean_text, re.IGNORECASE):
            return canonical_name

    return None


def parse_education_level(text: str) -> str | None:
    """Detect current or highest education level from input text.

    Args:
        text: User input string.

    Returns:
        Canonical education level string or None.
    """
    clean_text = (text or "").lower()

    if re.search(r"\b(ph\.?\s*d|phd|doctorate|doctoral)\b", clean_text, re.IGNORECASE):
        return "PhD"
    if re.search(
        r"\b(postgraduate(?:s)?|post[\s-]graduate(?:s)?|\bpg\b|master(?:\'s)?|m\.?\s*tech|mtech|m\.?\s*sc|msc|m\.?\s*phil|mphil)\b",
        clean_text,
        re.IGNORECASE,
    ):
        return "Postgraduate"
    if re.search(
        r"\b(undergraduate(?:s)?|under[\s-]graduate(?:s)?|\bug\b|b\.?\s*tech|btech|b\.e\.|b\.e\b|bachelor(?:\'s)?|college\s+student|engineering\s+student)\b",
        clean_text,
        re.IGNORECASE,
    ):
        return "Undergraduate"
    if re.search(r"\b(iti|diploma|polytechnic)\b", clean_text, re.IGNORECASE):
        return "ITI/Diploma"
    if re.search(
        r"\b(higher[\s-]?secondary|senior[\s-]?secondary|intermediate|\b11th\b|\b12th\b|class\s*(?:xi|xii|11|12)\b|\+2)\b",
        clean_text,
        re.IGNORECASE,
    ):
        return "Higher secondary (11th-12th)"
    if re.search(
        r"\b(pre[\s-]?matric|primary\s+school|middle\s+school|elementary\s+school|high\s+school|\b9th\b|\b10th\b|class\s*(?:ix|x|[1-9]|10)\b|standard\s*(?:ix|x|[1-9]|10)\b|school\s+student)\b",
        clean_text,
        re.IGNORECASE,
    ):
        return "School (up to 10th)"
    if re.search(r"\bnot\s+studying\b", clean_text, re.IGNORECASE):
        return "Not studying"
    return None


def parse_academic_percentage(text: str) -> float | None:
    """Conservatively extract qualifying academic percentage (0-100) from freeform text.

    Avoids confusing disability percentages (e.g. '40% disability') or interest/subsidy
    percentages with academic marks.
    """
    clean_text = (text or "").lower()
    if not clean_text:
        return None
    for match in re.finditer(
        r"\b(\d{1,3}(?:\.\d+)?)\s*%\s*(marks|aggregate|score|cgpa|percentage)?\b"
        r"|\b(?:marks|percentage|scored|score)\s*(?:of|is|:)?\s*(\d{1,3}(?:\.\d+)?)\s*(?:%|percent)?\b",
        clean_text,
        re.IGNORECASE,
    ):
        raw_val = match.group(1) or match.group(3)
        if not raw_val:
            continue
        val = float(raw_val)
        if not (0.0 <= val <= 100.0):
            continue
        context = clean_text[max(0, match.start() - 25) : min(len(clean_text), match.end() + 25)]
        if re.search(r"\b(disability|disabled|benchmark|handicap|subsidy|interest|discount|quota)\b", context):
            continue
        if match.group(2) or re.search(
            r"\b(marks|aggregate|score|percentage|exam|10th|12th|degree|graduate)\b", context
        ):
            return val
    return None


def parse_cgpa(text: str) -> tuple[float | None, float | None]:
    """Extract CGPA and explicit grading scale if stated; never invent a scale."""
    clean_text = (text or "").lower()
    if not clean_text:
        return None, None
    # Explicit scale: "8.5/10 cgpa", "cgpa 8.5 out of 10", "cgpa 3.6 on a scale of 4"
    m_scaled = re.search(
        r"\b(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*(?:cgpa|ogpa|gpa)\b"
        r"|\b(?:cgpa|ogpa|gpa)\s*(?:of|is|:)?\s*(\d+(?:\.\d+)?)\s*(?:/|out\s+of|on\s+a\s+scale\s+of)\s*(\d+(?:\.\d+)?)\b",
        clean_text,
        re.IGNORECASE,
    )
    if m_scaled:
        val = float(m_scaled.group(1) or m_scaled.group(3))
        scale = float(m_scaled.group(2) or m_scaled.group(4))
        if 0.0 < scale <= 10.0 and 0.0 <= val <= scale:
            return val, scale
    m_plain = re.search(r"\b(?:cgpa|ogpa|gpa)\s*(?:of|is|:)?\s*(\d+(?:\.\d+)?)\b", clean_text, re.IGNORECASE)
    if m_plain:
        val = float(m_plain.group(1))
        if 0.0 <= val <= 10.0:
            return val, None
    return None, None


def parse_landholding(text: str) -> tuple[float | None, str | None]:
    """Extract land size only when an explicit unit (acres or hectares) is stated."""
    clean_text = (text or "").lower()
    if not clean_text:
        return None, None
    m = re.search(r"\b(\d+(?:\.\d+)?)\s*(acres?|hectares?|ha)\b", clean_text, re.IGNORECASE)
    if not m:
        return None, None
    val = float(m.group(1))
    unit_raw = m.group(2).lower()
    unit = "acres" if unit_raw.startswith("acre") else "hectares"
    if 0.0 <= val <= 100_000.0:
        return val, unit
    return None, None


def parse_residency_years(text: str) -> float | None:
    """Extract continuous residency duration in years from freeform text."""
    clean_text = (text or "").lower()
    if not clean_text:
        return None
    m = re.search(
        r"\b(?:resident|residing|living|domicile)\b[^.!\n]{0,50}?\b"
        r"(?:for\s+(?:the\s+(?:past|last)\s+)?|for\s+more\s+than\s+|for\s+at\s+least\s+|more\s+than\s+|at\s+least\s+|past\s+|last\s+|since\s+)?"
        r"(\d{1,3}(?:\.\d+)?)\s*(?:years?|yrs?)\b",
        clean_text,
        re.IGNORECASE,
    )
    if m:
        years = float(m.group(1))
        if 0.0 <= years <= 120.0:
            return years
    return None


def parse_user_input(raw_text: str) -> tuple[UserProfile, list[str]]:
    """Convert unformatted citizen query into a structured UserProfile and missing fields list.

    Args:
        raw_text: Raw string provided by user.

    Returns:
        A tuple of:
            - UserProfile: Populated domain dataclass (undetected fields set to None).
            - list[str]: List of essential field names that could not be detected.
    """
    text = (raw_text or "").lower()

    age = parse_age(text)
    income = parse_income(text)
    student = parse_student_status(text)
    education_level = parse_education_level(text)
    community = parse_community(text)
    category = parse_category(text)
    if community and not category:
        category = TN_COMMUNITY_TO_CENTRAL.get(community.upper())
    gender = parse_gender(text)
    state = parse_state(text)
    academic_percentage = parse_academic_percentage(text)
    cgpa, cgpa_scale = parse_cgpa(text)
    land_size, land_unit = parse_landholding(text)
    residency_years = parse_residency_years(text)

    profile = UserProfile(
        age=age,
        income=income,
        student=student,
        category=category,
        gender=gender,
        state=state,
        community=community,
        education_level=education_level,
        academic_percentage=academic_percentage,
        cgpa=cgpa,
        cgpa_scale=cgpa_scale,
        land_size=land_size,
        land_unit=land_unit,
        residency_years=residency_years,
        raw_text=raw_text,
    )

    # Core fields essential for eligibility evaluation
    missing_fields: list[str] = []
    if age is None:
        missing_fields.append("age")
    if income is None:
        missing_fields.append("annual income")
    if student is None:
        missing_fields.append("student status")
    if category is None:
        missing_fields.append("category (General, OBC, SC, ST, EWS, Minority)")

    return profile, missing_fields

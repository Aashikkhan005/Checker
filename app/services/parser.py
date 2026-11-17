"""Natural language parser for extracting structured user profiles.

Converts freeform citizen descriptions (e.g., 'I am 22 years old student, income 2.5 lakh, OBC')
into validated UserProfile domain objects with word-boundary matching and robust regex.
"""

from __future__ import annotations

import re
from typing import Optional

from app.models import UserProfile


def parse_age(text: str) -> int:
    """Extract age from input text with support for various phrasing.

    Supported formats:
        - "22 years old", "22 years", "22 yr", "22yo", "22 y/o"
        - "age 22", "age: 22", "age - 22"
        - "I am 22"

    Args:
        text: Lowercased user input string.

    Returns:
        Integer age if found and within realistic human range (5-120), else 0.
    """
    patterns = [
        r"\b(\d{1,3})\s*(?:years?\s*old|years?|yrs?|yo|y/o)\b",
        r"\bage\s*[:=-]?\s*(\d{1,3})\b",
        r"\bi\s*am\s+(\d{1,3})\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            age = int(match.group(1))
            if 5 <= age <= 120:
                return age
    return 0


def parse_income(text: str) -> int:
    """Extract annual income in INR from input text.

    Supports:
        - Lakhs/Lacs: "2 lakh", "2.5 lakhs", "1.5 lac", "3L"
        - Thousands: "50k", "50 thousand"
        - Formatted raw numbers: "2,50,000", "200000"

    Args:
        text: Lowercased user input string.

    Returns:
        Annual income in INR as an integer, defaulting to 0 if not detected.
    """
    # 1. Check for decimal or integer lakh/lac expressions (e.g. 2.5 lakh)
    match_lakh = re.search(r"(\d+(?:\.\d+)?)\s*(?:lakhs?|lacs?|lac|\bl\b)", text)
    if match_lakh:
        return int(float(match_lakh.group(1)) * 100_000)

    # 2. Check for thousands / 'k' expressions (e.g. 50k, 80 thousand)
    match_k = re.search(r"(\d+(?:\.\d+)?)\s*(?:k|thousands?)\b", text)
    if match_k:
        return int(float(match_k.group(1)) * 1_000)

    # 3. Check for standard numeric representations (e.g. 2,50,000 or 250000)
    match_raw = re.search(r"(?:(?:rs\.?|inr|₹|income)\s*[:=-]?\s*)?(\d{1,3}(?:,\d{2,3})+|\d{4,9})\b", text)
    if match_raw:
        cleaned = match_raw.group(1).replace(",", "")
        try:
            return int(cleaned)
        except ValueError:
            pass

    return 0


def parse_category(text: str) -> str:
    """Detect demographic reservation category using strict word boundaries.

    Crucially uses word boundaries `\\b` to avoid matching substrings inside
    words (e.g., preventing 'student' from matching 'st').

    Args:
        text: Lowercased user input string.

    Returns:
        Normalized category: 'OBC', 'SC', 'ST', 'EWS', 'MINORITY', or 'GENERAL'.
    """
    if re.search(r"\b(obc-ncl|obc)\b", text):
        return "OBC"
    if re.search(r"\b(sc)\b", text):
        return "SC"
    if re.search(r"\b(st)\b", text):
        return "ST"
    if re.search(r"\b(ews)\b", text):
        return "EWS"
    if re.search(r"\b(minority|minorities)\b", text):
        return "Minority"
    if re.search(r"\b(general|gen|unreserved|ur|open)\b", text):
        return "GENERAL"
    return "GENERAL"


def parse_student_status(text: str) -> bool:
    """Determine whether the applicant is a student.

    Accounts for negative qualifiers such as 'not a student' or 'graduated'.

    Args:
        text: Lowercased user input string.

    Returns:
        True if current student status is indicated, False otherwise.
    """
    if re.search(r"\b(not\s+a\s+student|non-student|completed\s+studies|graduated|employed)\b", text):
        return False
    return bool(re.search(r"\b(student|studying|college|school|undergrad|pursuing|matric)\b", text))


def parse_user_input(raw_text: str) -> UserProfile:
    """Convert unformatted citizen query into a structured UserProfile.

    Args:
        raw_text: Raw string provided by the user via web form or API.

    Returns:
        Structured UserProfile with normalized values.
    """
    text = (raw_text or "").lower()
    return UserProfile(
        age=parse_age(text),
        income=parse_income(text),
        student=parse_student_status(text),
        category=parse_category(text),
        raw_text=raw_text,
    )

"""Content sanitization and URL validation security services.

Treats all scraped scheme text as untrusted third-party input. Provides multi-pass
HTML entity unescaping, markdown table rendering, strict tag/attribute allow-listing
via Bleach, and secure link protocol validation.
"""

from __future__ import annotations

import html
import re
from urllib.parse import urlparse

import bleach
import markdown

# Strict tag allow-list supporting typography, lists, hyperlinks, and markdown tables
ALLOWED_TAGS: list[str] = [
    "p",
    "br",
    "ul",
    "ol",
    "li",
    "strong",
    "em",
    "a",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
]

ALLOWED_ATTRIBUTES: dict[str, list[str]] = {
    "a": ["href"],
}

ALLOWED_PROTOCOLS: list[str] = ["http", "https"]

# Regex matching <br>, <br/>, <br />, <BR> variations
BR_TAG_REGEX: re.Pattern[str] = re.compile(r"<\s*br\s*/?>", re.IGNORECASE)


def decode_html_entities_stable(text: str, max_iterations: int = 10) -> str:
    """Recursively decode HTML entities until string stabilizes.

    Protects against multi-encoded strings such as '&amp;amp;amp;' or '&amp;lt;b&amp;gt;'.

    Args:
        text: Input string potentially containing nested HTML entities.
        max_iterations: Safety cap to prevent infinite loops.

    Returns:
        Fully resolved, entity-decoded text string.
    """
    if not text:
        return ""

    current = text
    for _ in range(max_iterations):
        unescaped = html.unescape(current)
        if unescaped == current:
            break
        current = unescaped

    return current


def normalize_linebreaks(text: str) -> str:
    """Convert raw HTML line break tags (<br>, <br/>) into standard newline characters."""
    if not text:
        return ""
    return BR_TAG_REGEX.sub("\n", text)


def sanitize_markdown(text: str) -> str:
    """Convert markdown text to safe HTML, sanitizing against XSS.

    Decodes entities repeatedly until stable, normalizes line breaks, renders
    markdown tables and formatting, and applies strict Bleach sanitization.

    Args:
        text: Untrusted text or markdown content.

    Returns:
        Sanitized HTML string safe for rendering.
    """
    if not text:
        return ""

    # Step 1: Decode entities until stable
    decoded = decode_html_entities_stable(text)

    # Step 2: Convert <br> tags to standard newlines before markdown processing
    clean_lines = normalize_linebreaks(decoded)

    # Step 3: Parse markdown with tables and extra typography extensions
    rendered_html = markdown.markdown(
        clean_lines,
        extensions=["tables", "extra"],
        output_format="html",
    )

    # Step 4: Sanitize HTML against strict allow-list
    safe_html = bleach.clean(
        rendered_html,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        protocols=ALLOWED_PROTOCOLS,
        strip=True,
    )

    return str(safe_html).strip()


def sanitize_plain_text(text: str) -> str:
    """Clean untrusted text into safe plain text with all HTML tags stripped and entities resolved."""
    if not text:
        return ""

    clean_lines = normalize_linebreaks(text)
    stripped = bleach.clean(clean_lines, tags=[], strip=True)
    return decode_html_entities_stable(str(stripped)).strip()


def sanitize_url(url: str | None) -> str | None:
    """Validate and filter untrusted URLs, permitting only http and https protocols.

    Completely drops 'javascript:', 'data:', 'file:', and malformed URLs.

    Args:
        url: Raw candidate URL string.

    Returns:
        Clean URL string if valid http/https, else None.
    """
    if not url or not isinstance(url, str):
        return None

    candidate = url.strip()
    if not candidate:
        return None

    try:
        parsed = urlparse(candidate)
        # Scheme must strictly be http or https, and netloc must be present
        if parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc):
            return candidate
    except Exception:
        return None

    return None

"""Fit rendered text into the internal OA budget without splitting links."""

import re
import unicodedata


def clean(value: str) -> str:
    return "".join(
        c for c in value if c in "\n\t" or unicodedata.category(c) not in {"Cc", "Cf", "Cs"}
    )


def format_markdown(text: str, max_chars: int = 1900) -> str:
    """Preserve complete Markdown lines and never escape already formatted links."""
    if not 1 <= max_chars <= 1900:
        raise ValueError("Invalid OA text budget")
    lines = []
    remaining = max_chars
    for line in clean(text).splitlines():
        line = line.strip()
        if not line:
            continue
        if len(line) > remaining:
            if re.search(r"://|www\.|\]\(|\S+@\S+", line, re.I):
                continue
            if remaining < 2:
                break
            line = line[: remaining - 1].rstrip() + "…"
        lines.append(line)
        remaining -= len(line) + 1
        if remaining <= 0:
            break
    return "\n".join(lines)

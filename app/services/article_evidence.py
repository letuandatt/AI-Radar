"""Conservative corrections for generated article summaries and individual claims."""

import re

# Only remove a trailing comparison after a cost, never a named reference or
# a clause in the middle of a sentence.
_COST_REFERENCE = re.compile(
    r"(?<=\bcost)\s+(?:compared (?:to|with)|relative to|versus)\s+"
    r"(?:(?:the|its|their)\s+)?(?P<target>baseline|competitors?)(?=[.!?](?:\s|$)|$)",
    re.IGNORECASE,
)
# A stray partial name followed by the full name, e.g. "Cop: Copilot Fusion".
_PARTIAL_NAME = re.compile(r"^(?P<part>[A-Za-z]{2,5}):\s+(?=(?P=part)[a-z])")


def clean_article_statement(text: str, source: str) -> str:
    """Keep the stated cost fraction without inventing a comparison group."""
    if (prefix := _PARTIAL_NAME.match(text)) and not re.search(
        rf"\b{prefix['part']}\b", source, re.IGNORECASE
    ):
        text = text[prefix.end() :]

    def keep_supported(match: re.Match[str]) -> str:
        term = match["target"].lower().removesuffix("s")
        if re.search(rf"\b{term}s?\b", source, re.IGNORECASE):
            return match.group()
        return ""

    return _COST_REFERENCE.sub(keep_supported, text)

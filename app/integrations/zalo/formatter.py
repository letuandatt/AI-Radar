"""Fit rendered text into the internal OA budget without splitting links."""

import re
import unicodedata
from ipaddress import ip_address
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from app.services.qa.models import ChatResponse, is_valid_citation_url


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


def safe_link(value: str) -> bool:
    if not is_valid_citation_url(value) or clean(value) != value or re.search(r'[<>"\x27]', value):
        return False
    host = urlsplit(value).hostname or ""
    try:
        return ip_address(host).is_global
    except ValueError:
        return (
            "." in host
            and not host.endswith((".local", ".localhost", ".internal"))
            and not re.fullmatch(r"[0-9.]+", host)
        )


class ZaloAnswerFormatter:
    fallback = "Mình chưa tìm thấy đủ bằng chứng trong kho tri thức để trả lời câu hỏi này."

    def format(self, response: ChatResponse, max_chars: int = 1900) -> str:
        if not 1 <= max_chars <= 1900:
            raise ValueError("Invalid answer budget")
        if not response.grounded or not response.citations:
            return self.fallback[:max_chars]
        text = clean(response.answer)
        if "<" in text:
            text = clean(BeautifulSoup(text, "html.parser").get_text(" "))
        text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
        text = re.sub(r"(?:\b[a-z][a-z0-9+.-]*:|www\.)\S+", "", text, flags=re.I)
        text = re.sub(r"\[K[0-9]+\]|[*_#\x60~<>\\]", "", text)
        text = " ".join(text.split())
        if not text:
            return self.fallback[:max_chars]
        links = []
        for citation in response.citations:
            url = citation.url
            if safe_link(url) and url not in links and len(url) <= 400:
                links.append(url)
            if len(links) == 3:
                break
        footer = ""
        for link in links:
            addition = ("\n\nNguồn\n" if not footer else "\n") + link
            if len(footer + addition) + min(100, len(text)) <= max_chars:
                footer += addition
        if not links:
            return self.fallback[:max_chars]
        body = format_markdown(text, max_chars - len(footer))
        return body + footer if body else self.fallback[:max_chars]

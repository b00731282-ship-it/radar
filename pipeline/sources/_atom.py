"""Minimal Atom parser (stdlib only)."""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from typing import List

NS = {"a": "http://www.w3.org/2005/Atom"}


def strip_html(s: str) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_atom(xml_text: str) -> List[dict]:
    root = ET.fromstring(xml_text)
    out = []
    for e in root.findall("a:entry", NS):
        link = e.find("a:link[@rel='alternate']", NS)
        content = e.find("a:content", NS)
        out.append({
            "id": (e.findtext("a:id", default="", namespaces=NS) or "").strip(),
            "title": (e.findtext("a:title", default="", namespaces=NS) or "").strip(),
            "link": link.get("href") if link is not None else "",
            "published": (e.findtext("a:published", default="", namespaces=NS) or "").strip(),
            "updated": (e.findtext("a:updated", default="", namespaces=NS) or "").strip(),
            "content_html": html.unescape(content.text or "") if content is not None else "",
            "author": (e.findtext("a:author/a:name", default="", namespaces=NS) or "").strip(),
        })
    return out

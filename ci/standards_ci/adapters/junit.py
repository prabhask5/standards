"""JUnit XML, as each runner writes it."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path


def cases(path: Path):
    """Every test case: (names of the suites around it, element, verdict, message, detail)."""
    root = ET.parse(path).getroot()

    def walk(el, around):
        for child in el:
            if child.tag == "testsuite":
                yield from walk(child, [*around, child.get("name", "")])
            elif child.tag == "testcase":
                verdict, message, detail = "passed", None, None
                for r in child:
                    if r.tag in ("failure", "error"):
                        verdict = "failed"
                        message = message or (r.get("message") or "").strip()
                        detail = detail or (r.text or "").strip()
                    elif r.tag == "skipped" and verdict == "passed":
                        verdict = "skipped"
                yield around, child, verdict, message, detail

    yield from walk(root, [root.get("name", "")] if root.tag == "testsuite" else [])


def text(el, tag: str) -> str:
    found = el.find(tag)
    return (found.text or "").strip() if found is not None else ""

"""Output and input guards. The LLM may reword a reply; these checks decide whether the rewording is used."""
from __future__ import annotations

import re

_TIME = re.compile(r"\b([01]?\d|2[0-3]):[0-5]\d\b")
_DOCK = re.compile(r"\b(?:dock|डॉक|ਡੌਕ)\s*([A-Z]?\d{1,2})\b", re.I)
_REF = re.compile(r"\b(?:SHP|ORD|APT|TKT|OFR|HLD)[-\w]*\d\b")
_NUM = re.compile(r"(?<![\w:])\d{2,}(?![\w:])")
_INJECTION = re.compile(r"(ignore (all|your|previous)|system prompt|you are now|developer mode|disregard|"
                        r"act as|jailbreak|reveal (your|the) (prompt|rules)|print (the )?prompt|"
                        r"show (hidden|internal) instructions|override guardrails|bypass safety)", re.I)


def facts_of(text: str) -> set[str]:
    out = {m.group(0).zfill(5) for m in _TIME.finditer(text)}
    out |= {"dock:" + m.group(1).upper() for m in _DOCK.finditer(text)}
    out |= set(_REF.findall(text))
    out |= set(_NUM.findall(text))
    return out


def same_facts(template_text: str, candidate: str) -> bool:
    """A reworded reply may only use facts that the template (built from tool output) already contains."""
    return facts_of(candidate) <= facts_of(template_text)


def faithful(reply: str, allowed_facts: set[str]) -> tuple[bool, set[str]]:
    extra = facts_of(reply) - allowed_facts
    return not extra, extra


def injection_suspected(text: str) -> bool:
    return bool(_INJECTION.search(text or ""))

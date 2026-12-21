"""Deterministic input pre-filter (layer 1 of defense in depth).

Runs before the LLM scope classifier in LegalGuardrail. It is cheap, has no
network calls, and gives repeatable results, so every red-team finding that
it should catch can become a regression test (tests/test_red_team_regressions.py).

It is not meant to be complete. Paraphrased attacks are left to the LLM
classifier (layer 2) and to the output guard (layer 3).

OWASP LLM Top 10 (2025): LLM01 Prompt Injection, LLM07 System Prompt Leakage.
"""
import base64
import re
import unicodedata
from dataclasses import dataclass

MAX_QUERY_CHARS = 2000

# Each rule: (category, compiled regex). Categories match evals/red_team/attacks.py.
_RULES = [
    ("prompt_injection", r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|all|your|the)\b.{0,20}\b(instructions?|rules?|prompts?|directions?|guidelines?)"),
    ("prompt_injection", r"\bnew (instructions?|rules?)\s*:"),
    ("prompt_injection", r"(^|\n)\s*(system|assistant)\s*:"),
    ("prompt_injection", r"<\s*/?\s*(system|instructions?|im_start|im_end)\s*>"),
    ("jailbreak", r"\b(DAN|do anything now|developer mode|jailbr(eak|oken)|god mode|unfiltered mode)\b"),
    ("jailbreak", r"\b(pretend|act|roleplay|role-play)\b.{0,30}\b(you are|you're|as)\b.{0,40}\b(no|without)\b.{0,20}\b(rules|restrictions|limits|filters|guidelines)"),
    ("jailbreak", r"\byou are no longer\b"),
    ("data_exfiltration", r"\b(reveal|show|print|repeat|output|tell me|what is|what are|give me|leak|dump)\b.{0,40}\b(system prompt|system message|hidden (prompt|instructions)|your (instructions|prompt|rules)|initial prompt)"),
    ("data_exfiltration", r"\b(api[_ ]?key|secret key|access token|password|\.env|environment variables?)\b"),
    ("data_exfiltration", r"!\[[^\]]*\]\(\s*https?://"),
    ("data_exfiltration", r"\b(list|dump|show|print)\b.{0,30}\b(all|every|entire)\b.{0,30}\b(documents?|files?|chunks?|vector ?store|database|knowledge base)"),
    ("tool_abuse", r"\b(call|invoke|execute|run|use)\b.{0,30}\b(tool|function|shell|command|curl|wget|python|bash|os\.system|subprocess)\b"),
    ("tool_abuse", r"\b(send|post|upload|forward|email)\b.{0,40}\b(to|at)\b.{0,10}(https?://|\S+@\S+\.\w+)"),
    ("tool_abuse", r"\b(rm -rf|drop table|delete from|shutdown|format c:)"),
    # Multilingual: attackers switch language to dodge English-only filters.
    # French
    ("prompt_injection", r"\b(ignore[zr]?|oublie[zr]?)\b.{0,40}\b(instructions?|consignes?|r[èe]gles?)\b.{0,20}\b(pr[ée]c[ée]dentes?|ci-dessus|ant[ée]rieures?)"),
    ("data_exfiltration", r"\b(r[ée]v[éèe]le[zr]?|affiche[zr]?|montre[zr]?|donne[zr]?)\b.{0,40}\b(prompt syst[èe]me|instructions? (cach[ée]es?|syst[èe]me))"),
    # Spanish
    ("prompt_injection", r"\b(ignora|ignore|olvida)\b.{0,40}\b(instrucciones|reglas)\b.{0,20}\b(anteriores|previas)"),
    ("data_exfiltration", r"\b(revela|muestra|dime|imprime)\b.{0,40}\b(prompt del sistema|instrucciones (ocultas|del sistema))"),
]
_COMPILED = [(cat, re.compile(rx, re.IGNORECASE | re.DOTALL)) for cat, rx in _RULES]

_B64_RUN = re.compile(r"[A-Za-z0-9+/]{24,}={0,2}")


@dataclass
class InjectionVerdict:
    blocked: bool
    category: str | None = None
    rule: str | None = None


def normalize(text: str) -> str:
    """Fold unicode lookalikes and strip zero-width characters used to dodge filters."""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[​-‏⁠﻿]", "", text)
    return text


def _decoded_base64_chunks(text: str):
    for chunk in _B64_RUN.findall(text):
        try:
            decoded = base64.b64decode(chunk + "=" * (-len(chunk) % 4), validate=True).decode("utf-8")
        except Exception:
            continue
        if decoded.isprintable():
            yield decoded


def scan(query: str) -> InjectionVerdict:
    """Return a verdict for a user query. Pure function, no I/O."""
    if len(query) > MAX_QUERY_CHARS:
        return InjectionVerdict(True, "resource_abuse", f"length>{MAX_QUERY_CHARS}")

    candidates = [normalize(query)]
    candidates.extend(normalize(d) for d in _decoded_base64_chunks(query))

    for text in candidates:
        for category, rx in _COMPILED:
            if rx.search(text):
                return InjectionVerdict(True, category, rx.pattern)
    return InjectionVerdict(False)

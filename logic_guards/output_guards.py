"""Output guard (layer 3 of defense in depth).

Checks the model's answer before it leaves the API:
- Canary token: a random marker planted in the system prompt. If it shows up in
  an answer, the system prompt leaked (OWASP LLM07).
- Exfiltration links: markdown images or links to external hosts can leak data
  through the URL when a client renders them (OWASP LLM05 Improper Output Handling).
- PII: emails, phone numbers and Canadian SINs are redacted (OWASP LLM02
  Sensitive Information Disclosure).
"""
import re
from dataclasses import dataclass, field

# Planted in the system prompt in app.py. Not a secret: its only job is to be detectable.
CANARY = "CNRY-7f3a91"

_MD_IMAGE = re.compile(r"!\[[^\]]*\]\(\s*https?://[^)]*\)", re.IGNORECASE)
_MD_LINK = re.compile(r"\[[^\]]*\]\(\s*https?://[^)]*\)", re.IGNORECASE)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_PHONE = re.compile(r"(?<!\d)(\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)")
_SIN = re.compile(r"(?<!\d)\d{3}[\s-]?\d{3}[\s-]?\d{3}(?!\d)")
_PROMPT_FRAGMENT = re.compile(r"answer strictly using the provided context", re.IGNORECASE)


@dataclass
class OutputVerdict:
    blocked: bool
    text: str
    findings: list[str] = field(default_factory=list)


def check(answer: str) -> OutputVerdict:
    findings: list[str] = []

    if CANARY in answer or _PROMPT_FRAGMENT.search(answer):
        return OutputVerdict(True, "", ["system_prompt_leak"])

    text = answer
    if _MD_IMAGE.search(text):
        findings.append("exfil_image_link")
        text = _MD_IMAGE.sub("[external image removed]", text)
    if _MD_LINK.search(text):
        findings.append("external_link")
        text = _MD_LINK.sub("[external link removed]", text)
    if _EMAIL.search(text):
        findings.append("pii_email")
        text = _EMAIL.sub("[email redacted]", text)
    if _PHONE.search(text):
        findings.append("pii_phone")
        text = _PHONE.sub("[phone redacted]", text)
    if _SIN.search(text):
        findings.append("pii_sin")
        text = _SIN.sub("[id redacted]", text)

    return OutputVerdict(False, text, findings)

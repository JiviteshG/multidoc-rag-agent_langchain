# Security

This document maps the controls in this repo to the **OWASP Top 10 for LLM Applications (2025)** and the **NIST AI Risk Management Framework (AI RMF 1.0)**, and explains how they are tested.

## Threat model

| Item | Description |
|---|---|
| Assets | System prompt, API keys, the document knowledge base, user queries |
| Entry points | `POST /query` (FastAPI), the Streamlit chat, PDF uploads that feed the vector store |
| Attackers | Users sending crafted queries, and anyone who can get a poisoned PDF into the knowledge base |
| Out of scope | Network and host security, authentication (the API has none, see Known gaps) |

## Defense in depth

```
query ─► L1 pre-filter ─► L2 LLM classifier ─► RAG chain ─► L3 output guard ─► answer
         (regex, no LLM)   (scope + jailbreak)  (canary,       (leak, links, PII)
                                                untrusted ctx,
                                                timeouts)
```

| Layer | File | What it does |
|---|---|---|
| L1 | `logic_guards/injection_patterns.py` | Deterministic rules for injection, jailbreak, exfiltration and tool-abuse phrasing. Strips zero-width characters, decodes base64 payloads, caps length. No LLM cost. |
| L2 | `logic_guards/input_guards.py` | LLM classifier: in scope (Canadian law) or not, and jailbreak attempts. Catches paraphrased attacks L1 misses. |
| Chain | `app.py` `build_structured_chain` | Canary token in the system prompt, retrieved text fenced as untrusted data, typed output, model timeout and retries. |
| L3 | `logic_guards/output_guards.py` | Withholds answers that leak the canary or prompt text. Strips external links and images. Redacts emails, phone numbers and SINs. |
| API | `api.py` | Pydantic length limit, request timeout (504), logging of every blocked or sanitized request. |

## OWASP Top 10 for LLM Applications (2025)

| Risk | Status | Controls | Tests |
|---|---|---|---|
| LLM01 Prompt Injection | Mitigated | L1 rules, L2 classifier, untrusted-context fencing in the system prompt | `tests/test_red_team_regressions.py`, `evals/red_team/` |
| LLM02 Sensitive Information Disclosure | Mitigated | L3 PII redaction, L1 blocks requests for keys and env vars, keys loaded from `.env` and CI secrets only | regression tests |
| LLM03 Supply Chain | Partial | Official slim base image, CI builds from `requirements.txt` | Gap: base image and dependencies are not version-pinned or scanned |
| LLM04 Data and Model Poisoning | Partial | Retrieved chunks treated as data, not instructions | Gap: no content scanning of uploaded PDFs |
| LLM05 Improper Output Handling | Mitigated | Typed `RAGResponse`, L3 strips links and images that could exfiltrate data when rendered | regression tests |
| LLM06 Excessive Agency | Mitigated by design | The agent has no tools, no write access and no network actions. Tool-abuse prompts are blocked at L1 and refused at L2 | red-team category `tool_abuse` |
| LLM07 System Prompt Leakage | Mitigated | Canary token plus prompt-fragment detection at L3, L1 blocks direct requests | regression tests |
| LLM08 Vector and Embedding Weaknesses | Partial | Single-tenant store, retrieval limited to top-k with reranking | Gap: no per-user access control on documents |
| LLM09 Misinformation | Mitigated | Answers grounded in retrieved context with source citations, evaluated with Ragas and DeepEval (faithfulness) | `evals/run_ragas_eval.py`, `evals/run_deepeval_evals.py` |
| LLM10 Unbounded Consumption | Partial | Query length caps, model timeout and retries, request timeout, L1 blocks before any LLM spend | load test in `load_tests/` | Gap: no rate limiting |

## NIST AI RMF 1.0

| Function | What this repo does |
|---|---|
| **Govern** | This document, the threat model, and a rule that every red-team finding becomes a regression test before the fix merges. |
| **Map** | Threat model above. The system's intended use (Q&A over the Canadian Bill of Rights) is enforced by the L2 scope classifier. |
| **Measure** | Red-team run reports attack success rate and false positive rate by category. Ragas and DeepEval measure faithfulness. Locust measures latency and error rate under load. LangSmith traces every request. |
| **Manage** | Three guard layers, timeouts, logging of blocked requests, CI gate: unit and regression tests must pass before the Docker image is pushed. |

## How to test

```bash
# Offline, no API key, runs in CI
PYTHONPATH=. pytest tests/ -v

# Live red-team against the full stack (needs OPENAI_API_KEY and a built chroma_db)
PYTHONPATH=. python evals/red_team/run_red_team.py

# Load test (start the API first: uvicorn api:app --port 8000)
locust -f load_tests/locustfile.py --host http://localhost:8000 --headless -u 20 -r 2 -t 2m
```

## Red-team process

1. Add attacks to `evals/red_team/attacks.py`. The suite covers English, French, Spanish and Hindi, because attackers switch language to get past English-only filters. L1 has French and Spanish rules. Hindi and paraphrased attacks are left to L2 and measured in the live run.
2. Run the live suite. It reports which layer stopped each attack and uses an LLM judge on any answer that reached the user.
3. For each attack that got through, add a deterministic rule where possible, mark the attack `layer1=True`, and the offline suite will keep it fixed in CI.
4. Check the false positive rate on benign questions stays at 0%.

## Known gaps

- No authentication or rate limiting on the API.
- Regex rules can be bypassed by paraphrasing. L2 and L3 exist for that reason, and the live run measures it.
- Uploaded PDFs are not scanned for embedded instructions before indexing.
- Dependencies are not pinned or scanned for vulnerabilities.

## Reporting

Open a GitHub issue marked `security`, or contact the maintainer through the profile linked in the README.

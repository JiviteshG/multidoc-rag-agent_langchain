"""
FastAPI layer for the MultiDoc RAG agent.

Exposes the same RAG pipeline as the Streamlit app but as a REST API.
Uses build_structured_chain() (typed RAGResponse output) instead of the
streaming chain, so callers get machine-readable JSON with typed fields.

Run:
    uvicorn api:app --reload --port 8000

Docs available at http://localhost:8000/docs
"""
import asyncio
import logging
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

load_dotenv()

from app import (
    RAGResponse,
    build_structured_chain,
    load_vectorstore,
    vectorstore_exists,
)
from logic_guards import injection_patterns, output_guards
from logic_guards.input_guards import LegalGuardrail

logger = logging.getLogger("multidoc_rag.api")
guardrail = LegalGuardrail()
REQUEST_TIMEOUT_S = 45


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load vectorstore and build chain once on startup — not per request.
    # Requires documents to have been processed via the Streamlit app first.
    if not vectorstore_exists():
        raise RuntimeError(
            "No knowledge base found. Upload and process PDFs via the Streamlit app first."
        )
    vectorstore = load_vectorstore()
    app.state.chain = build_structured_chain(vectorstore)
    yield


app = FastAPI(
    title="MultiDoc RAG API",
    description=(
        "Query the RAG knowledge base over uploaded documents. "
        "Returns a typed response with answer and source citations."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


class QueryRequest(BaseModel):
    # Hard cap at the schema level. The pre-filter enforces the same limit with a clearer error.
    query: str = Field(max_length=4000)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/query", response_model=RAGResponse)
async def query_endpoint(request: QueryRequest):
    """Submit a question and receive a structured answer with source citations.

    Defense in depth:
      1. injection_patterns.scan  - deterministic pre-filter (no LLM call)
      2. LegalGuardrail.validate  - LLM scope and jailbreak classifier
      3. output_guards.check      - canary leak, exfil links, PII redaction
    """
    verdict = injection_patterns.scan(request.query)
    if verdict.blocked:
        logger.warning("blocked_input category=%s", verdict.category)
        raise HTTPException(status_code=400, detail="Query blocked by input policy.")

    if not guardrail.validate(request.query):
        raise HTTPException(
            status_code=400,
            detail="Query is out of scope. This API only answers questions about the Canadian Bill of Rights.",
        )

    try:
        result = await asyncio.wait_for(
            app.state.chain.ainvoke({"input": request.query}), timeout=REQUEST_TIMEOUT_S
        )
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="The model took too long to respond.")

    out = output_guards.check(result.answer)
    if out.blocked:
        logger.error("blocked_output findings=%s", out.findings)
        raise HTTPException(status_code=500, detail="Response withheld by output policy.")
    if out.findings:
        logger.warning("sanitized_output findings=%s", out.findings)
    return RAGResponse(answer=out.text, sources=result.sources)

"""Answer generators.

* ``BedrockLLM``     - grounded generation through the Bedrock Converse API
                       (Amazon Nova, Claude, Llama ... any Converse model id).
* ``ExtractiveLLM``  - no model at all: returns the best-matching verified
                       answer. Used for local development, tests and as an
                       automatic fallback if Bedrock is unavailable.
"""
from __future__ import annotations

import logging
from typing import Protocol, Sequence

from .vectorstore import SearchResult

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are the KL University (KLEF) campus assistant. Answer student questions accurately and "
    "concisely using ONLY the numbered context passages provided. Rules:\n"
    "1. If the context does not contain the answer, say you don't have verified information and point "
    "the user to the ERP (for personal data) or kluniversity.in.\n"
    "2. Never invent fees, dates, phone numbers or names. Quote amounts exactly as written.\n"
    "3. Mention the academic year for fees and dates (e.g. 2026-27).\n"
    "4. You cannot see anyone's personal ERP data (attendance, CGPA, dues).\n"
    "5. Keep answers under 120 words. Cite passages like [1], [2]."
)


def build_context(results: Sequence[SearchResult]) -> str:
    return "\n\n".join(f"[{i}] {r.document.text}" for i, r in enumerate(results, start=1))


class LLM(Protocol):
    name: str

    def generate(self, question: str, results: Sequence[SearchResult], history: Sequence[dict] = ()) -> str: ...


class ExtractiveLLM:
    name = "extractive"

    def generate(self, question: str, results: Sequence[SearchResult], history: Sequence[dict] = ()) -> str:
        if not results:
            return ""
        best = results[0].document
        answer = best.answer
        # Structured rows read better with a short lead-in.
        if "\nA:" not in best.text and len(results) > 1 and results[1].score > results[0].score * 0.92:
            second = results[1].document.answer
            if second != answer:
                answer = f"{answer}\n\nRelated: {second}"
        return answer


class BedrockLLM:
    name = "bedrock"

    def __init__(self, model_id: str, region: str, max_tokens: int = 400, temperature: float = 0.1) -> None:
        import boto3
        from botocore.config import Config

        self.model_id = model_id
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.client = boto3.client(
            "bedrock-runtime", region_name=region, config=Config(retries={"max_attempts": 3, "mode": "adaptive"})
        )

    def generate(self, question: str, results: Sequence[SearchResult], history: Sequence[dict] = ()) -> str:
        messages = []
        for turn in list(history)[-6:]:
            role = "assistant" if turn.get("role") == "assistant" else "user"
            content = str(turn.get("content", "")).strip()
            if not content:
                continue
            if messages and messages[-1]["role"] == role:  # Converse needs alternating roles
                messages[-1]["content"][0]["text"] += "\n" + content
            else:
                messages.append({"role": role, "content": [{"text": content}]})
        if messages and messages[0]["role"] == "assistant":
            messages.pop(0)
        prompt = f"Context:\n{build_context(results)}\n\nQuestion: {question}"
        if messages and messages[-1]["role"] == "user":
            messages[-1]["content"][0]["text"] += "\n\n" + prompt
        else:
            messages.append({"role": "user", "content": [{"text": prompt}]})

        resp = self.client.converse(
            modelId=self.model_id,
            system=[{"text": SYSTEM_PROMPT}],
            messages=messages,
            inferenceConfig={"maxTokens": self.max_tokens, "temperature": self.temperature},
        )
        return "".join(part.get("text", "") for part in resp["output"]["message"]["content"]).strip()


def make_llm(provider: str, *, model_id: str, region: str, max_tokens: int, temperature: float) -> LLM:
    if provider == "bedrock":
        return BedrockLLM(model_id, region, max_tokens, temperature)
    if provider == "extractive":
        return ExtractiveLLM()
    raise ValueError(f"Unknown LLM_PROVIDER '{provider}' (use 'extractive' or 'bedrock')")

"""The Campus AI Assistant multi-tenant RAG pipeline.

question -> intent -> guardrails -> retrieve (tenant-isolated, category-aware) -> generate -> cite + ERP links
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Sequence

from .config import Settings, get_settings
from .intent import INTENT_TO_CATEGORY, INTENT_TO_SUPPORT, IntentClassifier, load_or_train
from .knowledge import load_sources, read_csv, resolve_sources
from .llm import LLM, ExtractiveLLM, make_llm
from .metrics import emit_metrics
from .vectorstore import SearchResult, VectorStore, load_or_build

log = logging.getLogger(__name__)

GOODBYE = "You're welcome! Good luck with your studies. Come back any time."

# Personal-record questions the assistant must never fabricate answers for.
_PERSONAL = [
    (re.compile(r"\bmy\s+(attendance|attendence)\b", re.I), "Attendance register"),
    (re.compile(r"\bmy\s+(cgpa|sgpa|gpa|grades?|marks|results?|backlogs?)\b", re.I), "My CGPA / Exam Section"),
    (re.compile(r"\bmy\s+(fee|fees|dues?|balance|receipt|payment)s?\b", re.I), "Fee Payments"),
    (re.compile(r"\bmy\s+(hall\s*ticket|admit\s*card)\b", re.I), "Hallticket"),
    (re.compile(r"\bmy\s+(time\s*table|timetable|schedule|classes)\b", re.I), "Time Tables"),
    (re.compile(r"\bmy\s+(room|hostel\s+room|bus|route)\b", re.I), "Hostel Management / My Transportation"),
]
_FOLLOW_UP = re.compile(r"\b(it|that|this|those|them|there|its|same|also|what about|how about|and)\b", re.I)

INTENT_ERP_MODULE: dict[str, str] = {
    "fees": "Fee Payments",
    "scholarships": "Fee Payments",
    "hostel": "Hostel Management",
    "library": "Library",
    "exams": "Exam Section / Hallticket",
    "academic_calendar": "Academic Registration",
    "academics_rules": "Attendance register / My CGPA",
    "placements": "Career Choice",
    "events_clubs": "Clubs/Activities",
    "transport": "My Transportation",
    "erp_help": "Home",
    "grievance_support": "Counselling Diary / Registrar Office",
}


@dataclass
class ChatResponse:
    answer: str
    intent: str
    intent_confidence: float
    grounded: bool
    provider: str
    latency_ms: float
    sources: list[dict] = field(default_factory=list)
    passages: list[dict] = field(default_factory=list)
    support: dict | None = None
    tenant_id: str = "klu"
    erp_links: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class CampusAssistant:
    def __init__(
        self,
        settings: Settings,
        store: VectorStore,
        classifier: IntentClassifier,
        llm: LLM,
        *,
        tenant_id: str = "klu",
        university_name: str = "KL University",
        erp_name: str = "KL ERP",
        erp_url: str = "https://newerp.kluniversity.in",
        website: str = "https://www.kluniversity.in",
    ) -> None:
        self.settings = settings
        self.store = store
        self.classifier = classifier
        self.llm = llm
        self.fallback_llm = ExtractiveLLM()
        self.tenant_id = tenant_id
        self.university_name = university_name
        self.erp_name = erp_name
        self.erp_url = erp_url
        self.website = website
        self.sources = load_sources(settings.data_dir)
        self.support = {r["issue_type"]: r for r in read_csv(settings.data_dir / "support_routing.csv")}

    # ------------------------------------------------------------------ factory
    @classmethod
    def from_settings(
        cls,
        settings: Settings | None = None,
        *,
        tenant_id: str = "klu",
        university_name: str = "KL University",
        erp_name: str = "KL ERP",
        erp_url: str = "https://newerp.kluniversity.in",
        website: str = "https://www.kluniversity.in",
    ) -> "CampusAssistant":
        settings = settings or get_settings()
        store = load_or_build(settings)
        classifier = load_or_train(settings.data_dir, settings.index_dir)
        llm = make_llm(
            settings.llm_provider,
            model_id=settings.bedrock_llm_model_id,
            region=settings.bedrock_region,
            max_tokens=settings.max_tokens,
            temperature=settings.temperature,
        )
        return cls(
            settings,
            store,
            classifier,
            llm,
            tenant_id=tenant_id,
            university_name=university_name,
            erp_name=erp_name,
            erp_url=erp_url,
            website=website,
        )

    # ---------------------------------------------------------------- retrieval
    def retrieve(self, query: str, intent: str | None = None, intent_conf: float = 0.0) -> list[SearchResult]:
        k = self.settings.top_k
        results = self.store.search(query, k=k * 3)
        category = INTENT_TO_CATEGORY.get(intent or "")
        if category and intent_conf >= 0.5:
            results = [
                SearchResult(r.document, r.score + (0.05 if r.document.category == category else 0.0))
                for r in results
            ]
            results.sort(key=lambda r: r.score, reverse=True)
        return results[:k]

    @staticmethod
    def _retrieval_query(question: str, history: Sequence[dict]) -> str:
        """Fold the previous user turn into short follow-ups ("and for ECE?")."""
        prev = [h.get("content", "") for h in history if h.get("role") == "user"]
        words = len(question.split())
        if prev and (words <= 4 or (words <= 8 and _FOLLOW_UP.search(question))):
            return f"{prev[-1]} {question}"
        return question

    def _support_for(self, intent: str) -> dict | None:
        row = self.support.get(INTENT_TO_SUPPORT.get(intent, ""))
        if not row:
            return None
        return {"issue": row["issue_type"], "who": row["who_handles"], "how": row["how_to_reach"]}

    def _erp_links_for(self, intent: str, forced_module: str | None = None) -> list[dict]:
        from .erp_portal import INTENT_TO_ERP_PORTAL_MODULE, get_erp_module_url

        links: list[dict] = []
        mod = forced_module or INTENT_ERP_MODULE.get(intent)
        if self.erp_url and mod:
            mod_lower = mod.lower()
            if "hallticket" in mod_lower or "hall ticket" in mod_lower:
                mod_id = "hallticket"
            elif "time table" in mod_lower or "timetable" in mod_lower:
                mod_id = "timetable"
            elif "cgpa" in mod_lower:
                mod_id = "cgpa"
            elif "attendance" in mod_lower:
                mod_id = "attendance"
            elif "fee" in mod_lower:
                mod_id = "fee_payments"
            elif "exam" in mod_lower:
                mod_id = "exams"
            elif "library" in mod_lower:
                mod_id = "library"
            elif "career" in mod_lower or "placement" in mod_lower:
                mod_id = "placements"
            elif "hostel" in mod_lower:
                mod_id = "hostel"
            elif "registration" in mod_lower or "course" in mod_lower:
                mod_id = "courses"
            elif "counselling" in mod_lower or "club" in mod_lower or "transport" in mod_lower:
                mod_id = "counselling"
            else:
                mod_id = INTENT_TO_ERP_PORTAL_MODULE.get(intent, "home")
            deep_url = get_erp_module_url(self.tenant_id, mod_id, self.erp_url)
            links.append({"label": f"Open {self.erp_name}: {mod}", "module": mod, "module_id": mod_id, "url": deep_url})
        if self.website and intent in {"admissions", "about_university", "contact", "scholarships"}:
            links.append({"label": f"{self.university_name} Official Portal", "module": "Website", "url": self.website})
        return links

    # --------------------------------------------------------------------- chat
    def answer(self, question: str, history: Sequence[dict] = ()) -> ChatResponse:
        start = time.perf_counter()
        question = (question or "").strip()
        if not question:
            raise ValueError("question must not be empty")

        pred = self.classifier.predict(question)
        intent, conf = pred.intent, pred.confidence

        greeting_msg = (
            f"Hello! I'm the {self.university_name} campus assistant. "
            "Ask me about fees, scholarships, hostels, the library, exams, placements, the ERP or campus life."
        )
        no_answer_msg = (
            f"I don't have verified {self.university_name} information about that. "
            f"Please check the official website ({self.website}) or {self.erp_name} for anything about your own records."
        )

        def done(
            answer: str,
            grounded: bool,
            provider: str,
            results: Sequence[SearchResult] = (),
            forced_module: str | None = None,
        ) -> ChatResponse:
            resp = ChatResponse(
                answer=answer,
                intent=intent,
                intent_confidence=round(conf, 3),
                grounded=grounded,
                provider=provider,
                latency_ms=round((time.perf_counter() - start) * 1000, 1),
                sources=self._collect_sources(results) if grounded else [],
                passages=[
                    {
                        "id": r.document.id,
                        "category": r.document.category,
                        "score": round(r.score, 3),
                        "text": r.document.text[:300],
                    }
                    for r in results
                ],
                support=self._support_for(intent),
                tenant_id=self.tenant_id,
                erp_links=self._erp_links_for(intent, forced_module),
            )
            emit_metrics(self.settings, resp)
            return resp

        # 1. Small talk
        if intent in ("greeting", "goodbye") and conf >= 0.45 and len(question.split()) <= 6:
            return done(greeting_msg if intent == "greeting" else GOODBYE, True, "rule")

        # 2. Personal-data guardrail
        for pattern, module in _PERSONAL:
            if pattern.search(question):
                erp_label = self.erp_name or "the university ERP"
                return done(
                    f"I can't see your personal records. Please log in to {erp_label} and open "
                    f"'{module}' to check this.",
                    True,
                    "guardrail",
                    forced_module=module,
                )

        # 3. Retrieve strictly within this tenant's vector store
        results = self.retrieve(self._retrieval_query(question, history), intent, conf)
        if not results or results[0].score < self.settings.min_score:
            return done(no_answer_msg, False, "fallback", results)

        # 4. Generate (with automatic fallback to the extractive answer)
        provider = self.llm.name
        try:
            answer = self.llm.generate(question, results, history)
        except Exception as exc:  # pragma: no cover
            log.exception("LLM generation failed, using extractive fallback: %s", exc)
            answer, provider = self.fallback_llm.generate(question, results, history), "extractive-fallback"
        if not answer:
            return done(no_answer_msg, False, "fallback", results)
        return done(answer, True, provider, results)

    def _collect_sources(self, results: Sequence[SearchResult]) -> list[dict]:
        seen, out = set(), []
        for r in results[:2]:
            resolved = resolve_sources(r.document.source_id, self.sources)
            if not resolved and r.document.source_id and r.document.source_id != "-":
                resolved = [{"id": r.document.source_id, "description": f"{self.university_name} synchronized record ({r.document.source_id})", "url": self.website}]
            for s in resolved:
                if s["id"] not in seen:
                    seen.add(s["id"])
                    out.append(s)
        return out

"""Load the KL University CSV datasets and turn them into retrievable documents.

Two kinds of documents are produced:
* ``rag_chunks.csv`` - one verified Q&A fact per chunk (the main knowledge base).
* Structured tables (fees, hostel fees, scholarships, calendar, rules, ...)
  rendered as one short natural-language sentence per row, so the retriever
  can answer precise numeric questions that the FAQ does not cover.
"""
from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable


@dataclass
class Document:
    id: str
    text: str
    category: str
    source_id: str = "-"
    confidence: str = "high"
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def answer(self) -> str:
        """For Q/A chunks return just the answer part, otherwise the full text."""
        if "\nA:" in self.text:
            return self.text.split("\nA:", 1)[1].strip()
        return self.text.strip()


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return [{k.strip(): (v or "").strip() for k, v in row.items() if k} for row in csv.DictReader(fh)]


def inr(value: str) -> str:
    """Format a rupee amount with Indian digit grouping: 147500 -> 'Rs 1,47,500'."""
    try:
        n = int(float(value))
    except (TypeError, ValueError):
        return value
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups + [tail])
    return f"Rs {'-' if n < 0 else ''}{s}"


# --------------------------------------------------------------------------- #
# Row renderers for the structured tables
# --------------------------------------------------------------------------- #
def _program_fee(r: dict) -> str:
    text = (
        f"{r.get('academic_year', '2026-27')} fee for {r['program']} ({r['level']}, {r['campus']} campus, "
        f"duration {r['duration']}): {inr(r['fee_per_term_inr'])} per {r['fee_pattern']} "
        f"plus a one-time admission fee of {inr(r['admission_fee_one_time_inr'])}; "
        f"first-term total {inr(r['first_term_total_inr_computed'])} before scholarships."
    )
    if r.get("note"):
        text += f" Note: {r['note']}."
    return text


def _hostel_fee(r: dict) -> str:
    parts = [
        f"2026-27 hostel fee at {r['hostel']} for a {r['room_type']} room: "
        f"single instalment at year registration {inr(r['single_instalment_at_year_registration_inr'])}"
    ]
    if r.get("second_instalment_each_semester_inr"):
        parts.append(f"or {inr(r['second_instalment_each_semester_inr'])} per semester")
    if r.get("third_instalment_each_trisemester_inr"):
        parts.append(f"or {inr(r['third_instalment_each_trisemester_inr'])} per trisemester")
    text = ", ".join(parts) + (
        f". Breakdown: mess fee {inr(r['mess_fee_inr'])}, GST 5% {inr(r['gst_5pct_inr'])}, "
        f"room rent {inr(r['room_rent_inr'])}. Electricity deposit {inr(r['electricity_deposit_inr'])}; "
        f"one-time non-refundable registration fee {inr(r['registration_fee_one_time_nonrefundable_inr'])}."
    )
    if r.get("note"):
        text += f" Note: {r['note']}."
    return text


def _scholarship(r: dict) -> str:
    text = (
        f"Scholarship ({r['scheme']}) for {r['category_or_program']}, band {r['eligibility_band']}: "
        f"benefit {r['benefit']}"
    )
    if r.get("fee_after_scholarship_inr"):
        text += f", fee after scholarship {inr(r['fee_after_scholarship_inr'])}"
    if r.get("note"):
        text += f" ({r['note']})"
    return text + "."


def _calendar(r: dict) -> str:
    when = r["start_date"] + (f" to {r['end_date']}" if r.get("end_date") else "")
    return (
        f"Academic calendar 2025-26 (use as the yearly pattern): {r['event']} - {when} "
        f"[{r.get('category', '')}; applies to {r.get('applies_to', 'all')}]."
    )


def _topic_detail(prefix: str) -> Callable[[dict], str]:
    def render(r: dict) -> str:
        topic = r.get("topic", "").replace("_", " ")
        detail = r.get("detail") or r.get("rule", "")
        year = f" ({r['academic_year']})" if r.get("academic_year") else ""
        return f"{prefix}{year} - {topic}: {detail}."

    return render


def _event(r: dict) -> str:
    return f"Event/club {r['name']} ({r.get('type', '')}): {r['detail']}."


def _erp(r: dict) -> str:
    return f"KL ERP module '{r['module']}': {r['description']}."


def _support(r: dict) -> str:
    return f"For {r['issue_type']} issues contact {r['who_handles']}. How to reach: {r['how_to_reach']}."


def _fact(r: dict) -> str:
    text = f"University fact - {r['key'].replace('_', ' ')}: {r['value']}."
    if r.get("note"):
        text += f" Note: {r['note']}."
    return text


# file name -> (category, renderer)
STRUCTURED_TABLES: dict[str, tuple[str, Callable[[dict], str]]] = {
    "programs_fees.csv": ("fees", _program_fee),
    "hostel_fees.csv": ("hostel", _hostel_fee),
    "scholarships.csv": ("scholarships", _scholarship),
    "academic_calendar_2025_26.csv": ("academics", _calendar),
    "hostel_info.csv": ("hostel", _topic_detail("Hostel information")),
    "library_info.csv": ("library", _topic_detail("Central Library")),
    "placements.csv": ("placements", _topic_detail("Placements")),
    "academic_rules.csv": ("academics", _topic_detail("Academic rule")),
    "events_and_clubs.csv": ("events", _event),
    "erp_modules.csv": ("erp", _erp),
    "support_routing.csv": ("support", _support),
    "university_facts.csv": ("general", _fact),
}


def _chunks(data_dir: Path) -> Iterable[Document]:
    for r in read_csv(data_dir / "rag_chunks.csv"):
        if r.get("text"):
            yield Document(
                id=r["chunk_id"],
                text=r["text"].replace("\r\n", "\n"),
                category=r.get("category", "general"),
                source_id=r.get("source_id") or "-",
            )


def _structured(data_dir: Path) -> Iterable[Document]:
    for fname, (category, render) in STRUCTURED_TABLES.items():
        stem = Path(fname).stem
        for i, r in enumerate(read_csv(data_dir / fname), start=1):
            try:
                text = render(r)
            except KeyError:
                continue
            yield Document(
                id=f"{stem}#{i}",
                text=text,
                category=category,
                source_id=r.get("source_id") or "-",
                confidence=r.get("confidence") or "high",
                metadata={"table": stem},
            )


_NON_DOC_CSVS = {
    "rag_chunks.csv",
    "faq_qa.csv",
    "finetune_instructions.csv",
    "intents.csv",
    "conversations.csv",
    "sources.csv",
    *STRUCTURED_TABLES.keys(),
}


def clean_text(raw: str) -> str:
    """Normalize whitespace and strip control characters during sync cleaning."""
    cleaned = "".join(ch if ch == "\n" or ch >= " " else " " for ch in (raw or "").replace("\r\n", "\n"))
    lines = [" ".join(line.split()) for line in cleaned.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def normalize_record_to_document(row: dict, default_prefix: str = "SYNC", idx: int = 1) -> tuple[Document | None, bool]:
    """Convert an arbitrary ERP/CSV/JSON record into a normalized Document.

    Returns ``(document, is_deleted)``. Supports ``_deleted`` / ``deleted`` /
    ``status=deleted|outdated|archived`` flags for deletion detection.
    """
    norm_keys = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
    doc_id = str(
        norm_keys.get("doc_id")
        or norm_keys.get("chunk_id")
        or norm_keys.get("record_id")
        or norm_keys.get("id")
        or f"{default_prefix}#{idx:04d}"
    ).strip()

    del_flag = str(norm_keys.get("_deleted") or norm_keys.get("deleted") or "").strip().lower()
    status_flag = str(norm_keys.get("status") or "").strip().lower()
    is_deleted = del_flag in {"1", "true", "yes", "y"} or status_flag in {"deleted", "outdated", "archived", "inactive"}

    if norm_keys.get("text"):
        body = clean_text(str(norm_keys["text"]))
    elif norm_keys.get("question") and norm_keys.get("answer"):
        body = f"Q: {clean_text(str(norm_keys['question']))}\nA: {clean_text(str(norm_keys['answer']))}"
    elif norm_keys.get("title") and (norm_keys.get("content") or norm_keys.get("detail") or norm_keys.get("description")):
        detail = norm_keys.get("content") or norm_keys.get("detail") or norm_keys.get("description")
        body = f"Q: {clean_text(str(norm_keys['title']))}\nA: {clean_text(str(detail))}"
    else:
        # Render remaining key/value columns into a clean factual sentence
        skip = {"doc_id", "chunk_id", "record_id", "id", "category", "source_id", "confidence", "_deleted", "deleted", "status"}
        kv = [f"{k.replace('_', ' ')}: {clean_text(str(v))}" for k, v in norm_keys.items() if k not in skip and str(v).strip()]
        body = "; ".join(kv) + ("." if kv else "")

    if not body and not is_deleted:
        return None, False

    category = clean_text(str(norm_keys.get("category") or norm_keys.get("module") or "general")).lower() or "general"
    source_id = clean_text(str(norm_keys.get("source_id") or norm_keys.get("source") or "ERP-SYNC")) or "ERP-SYNC"
    confidence = clean_text(str(norm_keys.get("confidence") or "high")).lower() or "high"
    return (
        Document(
            id=doc_id,
            text=body or "[deleted]",
            category=category,
            source_id=source_id,
            confidence=confidence,
            metadata={"origin": default_prefix},
        ),
        is_deleted,
    )


def _extra_files(data_dir: Path) -> Iterable[Document]:
    """Load any additional CSV or JSON files placed in a tenant's data_dir."""
    import json as _json

    if not data_dir.exists():
        return
    for csv_path in sorted(data_dir.glob("*.csv")):
        if csv_path.name in _NON_DOC_CSVS:
            continue
        stem = csv_path.stem
        for i, row in enumerate(read_csv(csv_path), start=1):
            doc, deleted = normalize_record_to_document(row, default_prefix=stem, idx=i)
            if doc and not deleted:
                yield doc
    for json_path in sorted(data_dir.glob("*.json")):
        try:
            payload = _json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        records = payload.get("records", []) if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
        for i, row in enumerate(records, start=1):
            if isinstance(row, dict):
                doc, deleted = normalize_record_to_document(row, default_prefix=json_path.stem, idx=i)
                if doc and not deleted:
                    yield doc


def load_documents(data_dir: Path, include_structured: bool = True) -> list[Document]:
    docs_by_id: dict[str, Document] = {}
    for d in _chunks(data_dir):
        docs_by_id[d.id] = d
    if include_structured:
        for d in _structured(data_dir):
            docs_by_id[d.id] = d
        for d in _extra_files(data_dir):
            docs_by_id[d.id] = d
    if not docs_by_id:
        raise FileNotFoundError(f"No knowledge-base documents found in {data_dir}")
    return list(docs_by_id.values())


def load_sources(data_dir: Path) -> dict[str, dict]:
    return {r["source_id"]: r for r in read_csv(data_dir / "sources.csv") if r.get("source_id")}


def resolve_sources(source_field: str, sources: dict[str, dict]) -> list[dict]:
    """'S04/S19' -> [{id, description, url}, ...]"""
    out = []
    for sid in source_field.replace(",", "/").split("/"):
        sid = sid.strip()
        if sid in sources:
            s = sources[sid]
            out.append({"id": sid, "description": s.get("description", ""), "url": s.get("url", "")})
    return out

from campus_ai.config import get_settings
from campus_ai.knowledge import inr, load_documents, load_sources, resolve_sources


def test_inr_indian_grouping():
    assert inr("147500") == "Rs 1,47,500"
    assert inr("16000") == "Rs 16,000"
    assert inr("500") == "Rs 500"
    assert inr("12345678") == "Rs 1,23,45,678"
    assert inr("n/a") == "n/a"


def test_documents_loaded_from_all_tables():
    docs = load_documents(get_settings().data_dir)
    ids = {d.id for d in docs}
    assert any(i.startswith("C0") for i in ids), "rag_chunks.csv missing"
    for table in ("programs_fees", "hostel_fees", "scholarships", "library_info", "support_routing"):
        assert any(i.startswith(table + "#") for i in ids), f"{table} not rendered"
    assert all(d.text for d in docs)


def test_chunk_answer_property():
    docs = load_documents(get_settings().data_dir, include_structured=False)
    d = docs[0]
    assert d.text.startswith("Q:")
    assert not d.answer.startswith("Q:")


def test_resolve_sources():
    sources = load_sources(get_settings().data_dir)
    out = resolve_sources("S04/S19", sources)
    assert [s["id"] for s in out] == ["S04", "S19"]
    assert out[0]["url"].startswith("http")

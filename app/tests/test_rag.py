import pytest


@pytest.mark.parametrize(
    "question, expected_fragment",
    [
        ("What time does the library close?", "midnight"),
        ("how much is the btech cse fee", "1,47,500"),
        ("minimum attendance needed to write exams", "75%"),
        ("where is KL university located", "Vaddeswaram"),
    ],
)
def test_answers_contain_verified_facts(assistant, question, expected_fragment):
    resp = assistant.answer(question)
    assert resp.grounded
    blob = resp.answer + " ".join(p["text"] for p in resp.passages)
    assert expected_fragment.lower() in blob.lower()


def test_greeting_is_rule_based(assistant):
    resp = assistant.answer("hello")
    assert resp.intent == "greeting"
    assert resp.provider == "rule"


def test_personal_data_guardrail(assistant):
    resp = assistant.answer("what is my attendance this semester?")
    assert resp.provider == "guardrail"
    assert "ERP" in resp.answer


def test_out_of_scope_is_not_grounded(assistant):
    resp = assistant.answer("zxqv blorf quantum pizza teleportation")
    assert not resp.grounded
    assert resp.sources == []


def test_follow_up_uses_history(assistant):
    history = [
        {"role": "user", "content": "what is the hostel fee for a non ac 4 bed room"},
        {"role": "assistant", "content": "..."},
    ]
    resp = assistant.answer("and for AC?", history)
    assert any(p["category"] == "hostel" for p in resp.passages)


def test_empty_question_rejected(assistant):
    with pytest.raises(ValueError):
        assistant.answer("   ")


def test_intent_classifier(assistant):
    assert assistant.classifier.predict("hostel mess fee").intent == "hostel"
    assert assistant.classifier.predict("when are the semester exams").intent in {"exams", "academic_calendar"}

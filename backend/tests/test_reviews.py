from app.reviews import clean_questions, merge_questions


def test_merge_keeps_reviewer_and_edited_questions_and_replaces_untouched_agent_ones():
    existing = [
        {"id": "a", "text": "Old agent question", "origin": "agent", "edited": False},
        {"id": "b", "text": "Which provider? (edited: they hinted at Mollie)", "origin": "agent", "edited": True},
        {"id": "c", "text": "My own question", "origin": "reviewer", "edited": False},
    ]
    out = merge_questions(existing, ["New agent question", "my own question"])
    texts = [q["text"] for q in out]
    assert "Old agent question" not in texts
    assert texts[:2] == ["Which provider? (edited: they hinted at Mollie)", "My own question"]
    assert texts.count("My own question") == 1 and "New agent question" in texts


def test_clean_questions_drops_empty_and_caps():
    out = clean_questions([{"text": "  "}, {"text": "x" * 999, "origin": "reviewer"}, "junk"])
    assert len(out) == 1 and len(out[0]["text"]) == 300 and out[0]["origin"] == "reviewer"


def test_rerun_keeps_order_and_ids_of_repeated_suggestions():
    existing = [{"id": "a", "text": "Which ERP?", "origin": "agent", "edited": False},
                {"id": "b", "text": "Old suggestion", "origin": "agent", "edited": False},
                {"id": "c", "text": "Which dealer groups exist?", "origin": "reviewer", "edited": False}]
    out = merge_questions(existing, ["Which ERP?", "Brand new"])
    assert [q["id"] for q in out[:2]] == ["a", "c"]
    assert [q["text"] for q in out] == ["Which ERP?", "Which dealer groups exist?", "Brand new"]

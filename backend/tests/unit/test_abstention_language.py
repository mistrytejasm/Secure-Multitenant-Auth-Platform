"""The "not found" reply must be in the question's language (evaluation finding F5b)."""

import uuid

from app.rag.generation import NOT_FOUND_BY_LANGUAGE, localize_abstention, not_found_text, validate_answer
from app.rag.retrieval import Candidate


def test_english_explanation_for_chinese_question_is_replaced():
    out = localize_abstention("The sources do not mention last year's revenue.", "公司去年的年收入是多少？")
    assert out == NOT_FOUND_BY_LANGUAGE["zh-cn"]


def test_explanation_in_the_right_language_is_kept():
    hindi = "स्रोतों में कर्मचारियों की संख्या का उल्लेख नहीं है।"
    assert localize_abstention(hindi, "कंपनी में कुल कितने कर्मचारी हैं?") == hindi
    english = "The sources do not mention the CEO's salary."
    assert localize_abstention(english, "What is the CEO's annual salary?") == english


def test_too_short_question_keeps_model_text():
    assert localize_abstention("Not in the sources.", "CEO?") == "Not in the sources."


def test_nothing_retrieved_message_follows_question_language():
    assert not_found_text("¿Cuál es el salario del director general?") == NOT_FOUND_BY_LANGUAGE["es"]
    assert not_found_text("Wer ist der Geschäftsführer der Firma?") == NOT_FOUND_BY_LANGUAGE["de"]
    assert not_found_text("??") == NOT_FOUND_BY_LANGUAGE["en"]


# --- the [NO_ANSWER] marker in the middle of a reply (found by the browser test) ---

def _source(text: str) -> Candidate:
    return Candidate(
        chunk_id=uuid.uuid4(), document_id=uuid.uuid4(), knowledge_base_id=uuid.uuid4(),
        document_name="travel_policy.md", content=text, section_path="Travel Policy",
        page_start=None, page_end=None, ordinal=0, version=1, token_count=20,
        content_hash="x", language="en",
    )


def test_marker_mid_reply_without_citations_is_an_abstention():
    raw = "The provided sources do not say who the CEO is. [NO_ANSWER] They only cover hotel rates."
    v = validate_answer(raw, [_source("Hotel rate is 180 EUR per night.")], 0.9, 0.1)
    assert v.abstained and v.grounding_status == "abstained"
    assert "[NO_ANSWER]" not in v.text and "CEO" in v.text


def test_marker_after_a_cited_partial_answer_is_removed_but_answer_kept():
    raw = "The hotel rate is 180 EUR per night [1]. [NO_ANSWER] The sources don't cover flights."
    v = validate_answer(raw, [_source("The maximum hotel rate is 180 EUR per night.")], 0.9, 0.1)
    assert not v.abstained and v.citations
    assert "[NO_ANSWER]" not in v.text


def test_reply_without_any_citation_is_an_abstention():
    v = validate_answer("The sources do not say who the CEO is.", [_source("Hotel rate is 180 EUR.")], 0.9, 0.1)
    assert v.abstained and v.text == "The sources do not say who the CEO is."

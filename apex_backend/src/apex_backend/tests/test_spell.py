"""SymSpell suggestion checks for the chat composer."""

from apex_backend.spell.service import suggest_word


def test_corrects_common_typos():
    recieve = suggest_word("recieve")
    assert recieve["accept"] == "receive"
    assert recieve["suggestions"][0] == "receive"

    assert suggest_word("teh")["accept"] == "the"
    assert suggest_word("becuase")["accept"] == "because"
    assert suggest_word("becau")["accept"] == "because"
    assert suggest_word("seperate")["accept"] == "separate"
    assert suggest_word("frm")["accept"] == "from"
    assert suggest_word("definately")["accept"] == "definitely"


def test_leaves_real_words_and_product_terms():
    for word in ("because", "hello", "the", "nse", "api", "gpt", "pdf", "dont"):
        result = suggest_word(word)
        assert result["suggestions"] == [], word
        assert result["accept"] is None, word


def test_ambiguous_typo_is_not_auto_accepted():
    result = suggest_word("wierd")
    assert "weird" in result["suggestions"]
    assert result["accept"] is None

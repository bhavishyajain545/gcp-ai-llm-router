import os

os.environ.setdefault("GUARD_RAILS_DIR", os.path.join(os.path.dirname(__file__), "rails"))

from app import _simple, analyze, mask  # noqa: E402


def test_mask_email_phone_pan():
    text, counts = mask("Contact Arjun Nair at arjun.nair1@example.in or +91 94370 48024, PAN NTKPL1151Q, card 4111 1111 1111 1111")
    assert "arjun.nair1@example.in" not in text and "<EMAIL_ADDRESS>" in text
    assert "94370 48024" not in text and "<IN_PHONE>" in text
    assert "4111 1111 1111 1111" not in text and "<CREDIT_CARD>" in text
    assert counts.get("EMAIL_ADDRESS") == 1 and counts.get("CREDIT_CARD") == 1 and counts.get("IN_PHONE") == 1


def test_plain_ops_text_untouched():
    text, counts = mask("Why are the shop-web pods in demo-apps restarting? Show the last 20 lines of logs.")
    assert counts == {} and "shop-web" in text


def test_only_simple_messages_can_be_masked():
    assert _simple([{"role": "user", "content": "hi"}])
    assert not _simple([{"role": "assistant", "content": None, "tool_calls": [{"id": "x"}]}])
    assert not _simple([{"role": "user", "content": [{"type": "text", "text": "hi"}]}])
    # what agentgateway sends for a tool round: role+content only, but a tool message / empty assistant turn
    assert not _simple([{"role": "user", "content": "hi"}, {"role": "assistant", "content": ""}, {"role": "tool", "content": "rows"}])


def test_platform_words_are_not_people():
    text, counts = mask("Transient FailedScheduling warnings in namespace mcp occurred; an intermittent Keycloak lookup error.")
    assert counts == {}, (counts, text)
    text, counts = mask("Arjun Nair asked about Keycloak.")
    assert counts.get("PERSON") == 1 and "Keycloak" in text and "Arjun" not in text
    _, counts = mask("Please call Ronald McDonald about the delivery.")
    assert counts.get("PERSON") == 1


def test_analyze_ignores_low_scores_and_empty():
    assert analyze("") == []
    assert analyze("   ") == []

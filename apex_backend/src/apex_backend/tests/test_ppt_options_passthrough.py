"""The presentation wizard's ppt_options must survive the frontend-body → ChatInstruction parse."""

from apex_backend.chat.endpoints import _parse_frontend_body


def _body(**extra):
    base = {
        "user": "testuser",
        "tool_id": "chatbot",
        "message": {"text": "Create a 3-slide deck", "message_id": "m1"},
        "session_id": "s1",
        "chat_id": "c1",
        "mode": "ppt",
    }
    base.update(extra)
    return base


def test_ppt_options_are_passed_through():
    inst = _parse_frontend_body(
        _body(ppt_options={"template": "bcg_green", "source_mode": "none", "force_new": True})
    )
    assert inst.ppt_options is not None
    assert inst.ppt_options.template == "bcg_green"
    assert inst.ppt_options.source_mode == "none"


def test_missing_ppt_options_is_none():
    assert _parse_frontend_body(_body()).ppt_options is None


def test_malformed_ppt_options_do_not_reject_the_chat():
    inst = _parse_frontend_body(_body(ppt_options={"source_mode": "bogus"}))
    assert inst.ppt_options is None
    inst = _parse_frontend_body(_body(ppt_options="not-a-dict"))
    assert inst.ppt_options is None

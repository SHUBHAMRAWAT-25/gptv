"""Check the outgoing no-thinking controls without contacting a model."""

import json
from contextlib import nullcontext

import pytest

import apex_backend.libs.llm.client as llm_client


class Response:
    status_code = 200

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": "Ready"}}]}

    def iter_lines(self):
        yield ("data: " + json.dumps({"choices": [{"delta": {"content": "Ready"}}]})).encode()
        yield b"data: [DONE]"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("provider,url,ollama", [
    ("ollama", "http://server:8080/v1/chat/completions", True),
    ("custom", "http://127.0.0.1:11434/v1/chat/completions", True),
    ("custom", "http://server:8000/v1/chat/completions", False),
])
def test_chat_sends_endpoint_specific_no_thinking(monkeypatch, stream, provider, url, ollama):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setattr(llm_client, "API_URL", url)
    monkeypatch.setattr(llm_client, "API_KEYS", ["local"])
    monkeypatch.setattr(llm_client, "_llm_capacity_guard", lambda kind: nullcontext())
    sent = []

    def post(api_url, **kwargs):
        sent.append((api_url, kwargs["json"]))
        return Response()

    monkeypatch.setattr(llm_client.requests, "post", post)
    call = llm_client.stream_chat if stream else llm_client.chat
    assert call([{"role": "user", "content": "Say Ready"}], max_tokens=32) == "Ready"
    assert len(sent) == 1
    payload = sent[0][1]
    assert payload["stream"] is stream
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}
    assert payload.get("reasoning_effort") == ("none" if ollama else None)


def test_separate_vision_endpoint_does_not_inherit_ollama_control(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(llm_client, "API_URL", "http://localhost:11434/v1/chat/completions")
    assert "reasoning_effort" not in llm_client._no_thinking_options(
        "https://api.groq.com/openai/v1/chat/completions"
    )
    assert llm_client._no_thinking_options(
        "http://localhost:11434/v1/chat/completions"
    )["reasoning_effort"] == "none"

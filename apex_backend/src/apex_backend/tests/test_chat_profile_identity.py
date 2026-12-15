"""Regression tests: chat profile access is bound to the verified identity.

Covers chat.admission._resolve_profile_identity / chat.instruction._parse_frontend_body and the
include_profile / update_profile switches in MemoryManager. No server,
database or model is used.
"""

import asyncio
from types import SimpleNamespace

import pytest

from apex_backend.chat import admission
from apex_backend.chat import instruction as chat_instruction
from apex_backend.episodic_memory.memory_manager import MemoryManager

DEV_FLAG = "APEX_DEV_TRUST_BODY_USER_FOR_PROFILE"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in (DEV_FLAG, "APEX_ENV", "NODE_ENV"):
        monkeypatch.delenv(name, raising=False)


def test_auth_on_uses_the_verified_subject():
    assert admission._resolve_profile_identity(True, {"sub": "alice"}, "alice") == ("alice", True, None)
    # No body user: the verified subject is used, never "default_user".
    assert admission._resolve_profile_identity(True, {"sub": "alice"}, "") == ("alice", True, None)


def test_auth_on_rejects_a_mismatched_body_user():
    login, allowed, error = admission._resolve_profile_identity(True, {"sub": "alice"}, "bob")
    assert (allowed, error) == (False, "USER_IDENTITY_MISMATCH")


@pytest.mark.parametrize("payload", [None, {}, {"sub": ""}])
def test_auth_on_without_a_verified_subject_is_rejected(payload):
    assert admission._resolve_profile_identity(True, payload, "alice")[1:] == (False, "AUTH_INVALID_TOKEN")


def test_auth_off_ignores_the_body_user_unless_local_dev_allows_it(monkeypatch):
    assert admission._resolve_profile_identity(False, None, "alice") == ("alice", False, None)

    monkeypatch.setenv(DEV_FLAG, "1")
    assert admission._resolve_profile_identity(False, None, "alice") == ("alice", True, None)
    assert admission._resolve_profile_identity(False, None, "") == ("", False, None)

    monkeypatch.setenv("APEX_ENV", "production")
    assert admission._resolve_profile_identity(False, None, "alice") == ("alice", False, None)


def test_frontend_body_without_user_no_longer_becomes_default_user():
    instruction = chat_instruction._parse_frontend_body({"tool_id": "chatbot", "message": "hi", "session_id": "s1"})
    assert instruction.login_id == ""


class _Manager:
    """MemoryManager with only what the two switches touch."""

    @staticmethod
    def make(semantic_search_enabled=False):
        manager = MemoryManager.__new__(MemoryManager)
        manager.config = SimpleNamespace(
            semantic_search_enabled=semantic_search_enabled, summary_enabled=True)
        manager.persona_calls = []
        manager.summary_calls = []

        async def get_persona_facts(login_id, temporary_chat=False):
            manager.persona_calls.append(login_id)
            return []

        async def update_user_summary(**kwargs):
            manager.summary_calls.append(kwargs["login_id"])

        manager.get_persona_facts = get_persona_facts
        manager._update_user_summary = update_user_summary
        return manager


async def test_profile_is_not_read_without_a_verified_identity():
    manager = _Manager.make()

    class Oracle:
        async def list_conversation_summary_candidates(self, *args, **kwargs):
            return []

    manager.oracle_dal = Oracle()
    manager.config.memory_recent_summary_limit = 3

    assert await manager.build_memory_context("alice", "q", include_profile=False) is None
    assert manager.persona_calls == []

    await manager.build_memory_context("alice", "q")
    assert manager.persona_calls == ["alice"]


async def test_profile_is_not_updated_without_a_verified_identity():
    manager = _Manager.make(semantic_search_enabled=False)

    async def settle():
        # The profile update runs as a background task.
        pending = list(getattr(manager, "_background_tasks", ()))
        if pending:
            await asyncio.gather(*pending)

    await manager.ingest_turn("alice", "c1", "I'm a Data Engineer.", "ok", update_profile=False)
    await settle()
    assert manager.summary_calls == []

    await manager.ingest_turn("alice", "c1", "I'm a Data Engineer.", "ok")
    await settle()
    assert manager.summary_calls == ["alice"]

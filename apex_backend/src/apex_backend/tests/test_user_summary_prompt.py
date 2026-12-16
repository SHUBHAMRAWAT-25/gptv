"""Mocked integration tests for the registry-driven summary-update prompt and
the incremental-operations flow in UserSummaryService.update_from_turn.

The LLM is replaced by a stub patched over ``apex_backend.libs.llm.chat``, and
Oracle by an in-memory fake that only records what would be written, so no
model, Redis or database is touched.
"""

import json
import re
from copy import deepcopy
from types import SimpleNamespace

import pytest

from apex_backend.episodic_memory import summary_registry as reg
from apex_backend.episodic_memory import summary_updates as su
from apex_backend.episodic_memory import user_summary

PROMPT = user_summary._SUMMARY_MERGE_SYSTEM_PROMPT
LOGIN = "sandip.k"
HUMAN = "I'm a Senior Data Engineer at BGN and I lead the Apex Memory Service project."
AI = "Thanks, noted."


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class FakeLLM:
    """Stands in for llm_client.chat and records every call."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, messages, temperature, max_tokens, call_site=None):
        self.calls.append({
            "messages": deepcopy(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "call_site": call_site,
        })
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FakeOracle:
    """In-memory stand-in: returns a stored summary and records upserts.

    Any other attribute access fails, so an unexpected DAL call is visible.
    """

    def __init__(self, existing=None):
        self.existing = existing
        self.upserts = []

    async def get_user_summary_json(self, login_id):
        return deepcopy(self.existing)

    async def upsert_user_summary(self, login_id, summary_json, summary_text):
        self.upserts.append({
            "login_id": login_id,
            "summary_json": deepcopy(summary_json),
            "summary_text": summary_text,
        })
        return True


@pytest.fixture
def install_llm(monkeypatch):
    def install(*responses):
        fake = FakeLLM(responses)
        import apex_backend.libs.llm as llm_pkg
        monkeypatch.setattr(llm_pkg, "chat", fake)
        return fake
    return install


def make_service(existing=None):
    config = SimpleNamespace(memory_extraction_max_chars=6000, summary_session_ttl_s=60)
    oracle = FakeOracle(existing)
    service = user_summary.UserSummaryService(config, oracle)

    def no_redis():
        raise AssertionError("update_from_turn must not use Redis")

    service._redis = no_redis
    return service, oracle


def summary_with(**sections):
    summary = user_summary._empty_summary()
    summary["profile"]["login_id"] = LOGIN
    for key, value in sections.items():
        if isinstance(summary.get(key), dict) and isinstance(value, dict):
            summary[key].update(value)
        else:
            summary[key] = value
    return summary


# ---------------------------------------------------------------------------
# Prompt content
# ---------------------------------------------------------------------------

def test_prompt_is_generated_from_registry():
    assert PROMPT == user_summary._build_summary_merge_system_prompt()
    for rendered in (
        reg.render_structure_json(),
        reg.render_field_definitions(),
        reg.render_format_legend(),
        reg.render_overlap_rules(),
        reg.render_fallback_rules(),
        reg.render_exclusion_rules(),
        reg.render_legacy_aliases(),
    ):
        assert rendered and rendered in PROMPT


def test_prompt_defines_every_registered_path_with_type_and_example():
    for spec in reg.iter_fields():
        line = reg.render_field_line(spec)
        assert line in PROMPT, spec.path
        assert f"- {spec.path} ({reg.type_label(spec)}): {spec.description}" in line
        if spec.path not in reg.CHILDREN and spec.model_writable:
            assert "e.g. " + json.dumps(spec.examples[0], ensure_ascii=False,
                                        separators=(",", ":")) in line, spec.path
        if spec.status == reg.LEGACY:
            assert f"write new information to {spec.prefer}" in line, spec.path
        if spec.path in reg.SECTIONS and spec.path != reg.FALLBACK_SECTION:
            assert f"fallback: {reg.fallback_path(spec.path)}" in line, spec.path


def test_prompt_structure_lists_all_sections_in_order():
    start = PROMPT.index('{"profile"')
    end = PROMPT.index("]}", start) + 2
    structure = json.loads(PROMPT[start:end])
    assert tuple(structure) == reg.SECTION_ORDER
    for name, value in structure.items():
        assert isinstance(value, dict) == (reg.SECTIONS[name].container == reg.OBJECT)


def test_prompt_includes_overlap_fallback_exclusion_and_legacy_rules():
    for rule in reg.OVERLAP_RULES:
        assert rule.guidance in PROMPT, rule.id
    for _, text in reg.FALLBACK_STEPS:
        assert text in PROMPT
    for text in reg.FALLBACK_RULES:
        assert text in PROMPT
    for rule in reg.EXCLUSION_RULES:
        assert rule.description in PROMPT, rule.id
    for alias in reg.ALIASES:
        if alias.kind == reg.ALIAS_STORED_PATH:
            assert alias.alias in PROMPT, alias.alias
    for text in reg.REGISTRY_MAINTENANCE_RULES:
        assert text not in PROMPT


def test_prompt_never_encourages_arbitrary_keys():
    lowered = PROMPT.lower()
    assert "create a descriptive snake_case key" not in lowered
    assert "do not force it into an incorrect field" not in lowered
    assert "when applicable" not in lowered
    assert re.search(r"\bcreate\b[^.\n]*\bkey", lowered) is None
    assert "Use only registered paths. Never invent new JSON keys." in PROMPT
    assert "Never write them; write the registered path" in PROMPT


def test_prompt_requires_the_operations_response_format():
    for text in (
        "Return exactly one valid JSON object and nothing else.",
        "Do not return Markdown, code fences, explanations, or comments.",
        "return only the changes it makes to existing_summary as operations",
        "Do not return the summary itself.",
        '{"operations":[{"op":"add|set|remove|move","path":"<registered path>"',
        '{"operations":[]}',
        "- add: new information.",
        "- set: a correction or replacement",
        "- remove: an explicit withdrawal.",
        "- move: moves a project",
    ):
        assert text in PROMPT, text
    for removed in (
        "Return the COMPLETE updated summary",
        "Merge nested objects recursively.",
        "return existing_summary unchanged",
    ):
        assert removed not in PROMPT, removed


def test_prompt_requires_user_evidence_for_corrections_and_withdrawals():
    assert ("- evidence: required for set, remove and move: the exact words from the "
            "User message") in PROMPT
    assert "Operations without matching evidence are rejected." in PROMPT
    assert "Use set only when the User explicitly corrects or replaces something" in PROMPT
    assert "remove only when the User explicitly withdraws it" in PROMPT
    assert "Never base a correction or withdrawal on the Assistant message" in PROMPT
    assert ("every durable professional fact that the USER explicitly states or "
            "confirms") in PROMPT
    assert "anything only the Assistant said" in PROMPT
    assert "Never store it, even when the user provides it" in PROMPT


EXAMPLE_BASE = {
    "profile": {"login_id": LOGIN},
    "technical_skills": ["Perl"],
    "current_projects": [{"project_name": "Recon"}],
    "team_structure": {"manager": "Hemang"},
}


@pytest.mark.parametrize("user_text, response", user_summary._OPERATION_EXAMPLES)
def test_prompt_examples_are_rendered_and_valid(user_text, response):
    assert f"User: {json.dumps(user_text, ensure_ascii=False)}" in PROMPT
    assert "Response: " + json.dumps(response, ensure_ascii=False,
                                     separators=(",", ":")) in PROMPT
    operations, problems = user_summary.prepare_operations(response, user_text)
    assert problems == []
    if operations:
        result = su.apply_profile_update(EXAMPLE_BASE, {"operations": operations})
        assert result.accepted, result.errors
        assert result.changed


def test_prompt_examples_cover_every_operation():
    used = {op["op"] for _, response in user_summary._OPERATION_EXAMPLES
            for op in response["operations"]}
    assert used == set(su.OPERATIONS)
    assert any(not response["operations"] for _, response in user_summary._OPERATION_EXAMPLES)


# ---------------------------------------------------------------------------
# Response parsing and evidence checks
# ---------------------------------------------------------------------------

OPS = {"operations": [{"op": "add", "path": "technical_skills", "value": ["Python"]}]}


@pytest.mark.parametrize("raw", [
    json.dumps(OPS),
    "<think>plan</think>```json\n" + json.dumps(OPS) + "\n```",
    "Here are the changes: " + json.dumps(OPS) + " Done.",
])
def test_parse_operations_json_accepts_wrapped_responses(raw):
    assert user_summary.parse_operations_json(raw) == OPS


def test_parse_operations_json_returns_outer_object_with_nested_objects():
    nested = {"operations": [{"op": "set", "path": "current_projects[].status",
                              "match": {"project_name": "Apex"}, "value": "active",
                              "evidence": "Apex is active"}]}
    assert user_summary.parse_operations_json("Result: " + json.dumps(nested)) == nested


@pytest.mark.parametrize("raw", [
    "", "no json here", "[1, 2]",
    json.dumps({"profile": {"name": "Sandip"}, "technical_skills": ["Python"]}),
])
def test_parse_operations_json_rejects_other_responses(raw):
    assert user_summary.parse_operations_json(raw) is None


def test_prepare_operations_strips_evidence_and_checks_it():
    message = 'Actually, my manager is now "Anita Rao"! Also I use Go.'
    response = {"operations": [
        {"op": "set", "path": "team_structure.manager", "value": "Anita Rao",
         "evidence": "MY MANAGER IS NOW ANITA RAO"},
        {"op": "add", "path": "technical_skills", "value": "Go", "evidence": "I use Go."},
        {"op": "add", "path": "profile.notes", "value": "Likes Go"},
    ]}
    operations, problems = user_summary.prepare_operations(response, message)
    assert problems == []
    assert all("evidence" not in op for op in operations)
    assert response["operations"][0]["evidence"] == "MY MANAGER IS NOW ANITA RAO"


@pytest.mark.parametrize("operation, problem", [
    ({"op": "set", "path": "profile.designation", "value": "Lead"}, "needs evidence"),
    ({"op": "remove", "path": "technical_skills", "value": "Perl", "evidence": " "},
     "needs evidence"),
    ({"op": "remove", "path": "technical_skills", "value": "Perl", "evidence": "no"},
     "needs evidence"),
    ({"op": "move", "path": "current_projects", "match": {"project_name": "Apex"},
      "to": "previous_projects", "evidence": "Apex is finished"}, "is not in the User message"),
    ({"op": "set", "path": "profile.designation", "value": "Lead", "evidence": 42},
     "needs evidence"),
])
def test_prepare_operations_rejects_missing_or_unmatched_evidence(operation, problem):
    operations, problems = user_summary.prepare_operations(
        {"operations": [operation]}, "I now work mostly on dashboards."
    )
    assert len(problems) == 1 and problem in problems[0]


@pytest.mark.parametrize("data", [
    {"operations": "add"}, {"ops": []}, {"operations": [], "summary": {}}, [],
])
def test_prepare_operations_rejects_wrong_shapes(data):
    operations, problems = user_summary.prepare_operations(data, "text")
    assert operations is None and problems


# ---------------------------------------------------------------------------
# Execution flow with a mocked LLM
# ---------------------------------------------------------------------------

def ops(*operations):
    return json.dumps({"operations": list(operations)})


async def test_one_llm_call_with_registry_prompt_and_unchanged_message_layout(install_llm):
    llm = install_llm(ops(
        {"op": "add", "path": "profile.designation", "value": "Senior Data Engineer"},
        {"op": "add", "path": "profile.company", "value": "BGN"},
        {"op": "add", "path": "current_projects", "value": {
            "project_name": "Apex Memory Service", "user_role": "Lead"}},
    ))
    service, oracle = make_service()

    assert await service.update_from_turn(LOGIN, HUMAN, AI) is True

    assert len(llm.calls) == 1
    call = llm.calls[0]
    assert (call["temperature"], call["max_tokens"], call["call_site"]) == (
        0.0, 2048, "summary_merge"
    )
    system, user = call["messages"]
    assert system == {"role": "system", "content": PROMPT}
    assert user == {"role": "user", "content": (
        f"existing_summary: {json.dumps(summary_with(), ensure_ascii=False)}\n\n"
        f"User: {HUMAN}\nAssistant: {AI}"
    )}

    assert len(oracle.upserts) == 1
    stored = oracle.upserts[0]
    assert stored["login_id"] == LOGIN
    expected = summary_with(
        profile={"designation": "Senior Data Engineer", "company": "BGN"},
        current_projects=[{"project_name": "Apex Memory Service", "user_role": "Lead"}],
    )
    assert stored["summary_json"] == expected
    assert stored["summary_text"] == user_summary.summary_to_text(expected)


async def test_fallback_fields_are_stored(install_llm):
    existing = summary_with(current_projects=[{"project_name": "Apex"}])
    install_llm(ops(
        {"op": "add", "path": "profile.notes", "value": "Joined BGN in 2021"},
        {"op": "add", "path": "current_projects[].notes",
         "match": {"project_name": "Apex"}, "value": "Uses a shared staging cluster"},
        {"op": "add", "path": "additional_information",
         "value": "Company is migrating to SAP S/4HANA in 2027"},
    ))
    service, oracle = make_service(existing)

    assert await service.update_from_turn(LOGIN, HUMAN, AI) is True

    stored = oracle.upserts[0]["summary_json"]
    assert stored["profile"]["notes"] == ["Joined BGN in 2021"]
    assert stored["current_projects"] == [
        {"project_name": "Apex", "notes": ["Uses a shared staging cluster"]},
    ]
    assert stored["additional_information"] == ["Company is migrating to SAP S/4HANA in 2027"]
    assert {a.status for a in reg.audit_summary(stored)} == {reg.AUDIT_AUTHORITATIVE}


async def test_correction_with_evidence_keeps_legacy_data_in_step(install_llm):
    existing = {
        "Name": "Sandip",
        "profile": {"login_id": LOGIN, "full_name": "Sandip K", "favourite_editor": "vim"},
        "professional_experience": {"manager": "Hemang", "manager_name": "Hemang"},
        "team_structure": {"manager": "Hemang"},
        "current_projects": ["Apex"],
        "legacy_root": "kept",
    }
    message = "Correction: my manager is now Anita Rao. I also use Python daily."
    llm = install_llm(ops(
        {"op": "set", "path": "team_structure.manager", "value": "Anita Rao",
         "evidence": "my manager is now Anita Rao"},
        {"op": "add", "path": "technical_skills", "value": "Python"},
    ))
    service, oracle = make_service(existing)

    assert await service.update_from_turn(LOGIN, message, AI) is True

    sent = llm.calls[0]["messages"][1]["content"]
    sent_summary = json.loads(sent[len("existing_summary: "):sent.index("\n\nUser: ")])
    assert sent_summary == user_summary._normalize_summary(deepcopy(existing)) | {
        "profile": {"login_id": LOGIN, "full_name": "Sandip K",
                    "favourite_editor": "vim", "name": "Sandip"},
    }
    stored = oracle.upserts[0]["summary_json"]
    assert stored["team_structure"]["manager"] == "Anita Rao"
    assert stored["professional_experience"] == {"manager": "Anita Rao",
                                                 "manager_name": "Anita Rao"}
    assert stored["profile"] == {"login_id": LOGIN, "full_name": "Sandip K",
                                 "favourite_editor": "vim", "name": "Sandip"}
    assert stored["current_projects"] == ["Apex"]
    assert stored["legacy_root"] == "kept"
    assert stored["technical_skills"] == ["Python"]


async def test_withdrawal_and_project_completion_with_evidence(install_llm):
    existing = summary_with(
        technical_skills=["Python", "Perl"],
        current_projects=[{"project_name": "Recon", "status": "active", "legacy_flag": True}],
        team_structure={"manager": "Hemang"},
        professional_experience={"manager": "Hemang"},
    )
    message = ("I don't use Perl any more, we finished Recon last week, "
               "and I no longer report to Hemang.")
    install_llm(ops(
        {"op": "remove", "path": "technical_skills", "value": "Perl",
         "evidence": "I don't use Perl any more"},
        {"op": "move", "path": "current_projects", "match": {"project_name": "Recon"},
         "to": "previous_projects", "evidence": "we finished Recon last week"},
        {"op": "set", "path": "previous_projects[].status", "match": {"project_name": "Recon"},
         "value": "completed", "evidence": "we finished Recon last week"},
        {"op": "remove", "path": "team_structure.manager",
         "evidence": "I no longer report to Hemang"},
    ))
    service, oracle = make_service(existing)

    assert await service.update_from_turn(LOGIN, message, AI) is True

    stored = oracle.upserts[0]["summary_json"]
    assert stored["technical_skills"] == ["Python"]
    assert stored["current_projects"] == []
    assert stored["previous_projects"] == [
        {"project_name": "Recon", "status": "completed", "legacy_flag": True},
    ]
    assert "manager" not in stored["team_structure"]
    assert "manager" not in stored["professional_experience"]


@pytest.mark.parametrize("operation", [
    {"op": "set", "path": "team_structure.manager", "value": "Anita Rao"},
    {"op": "set", "path": "team_structure.manager", "value": "Anita Rao",
     "evidence": "my new manager is Anita Rao"},
    {"op": "remove", "path": "technical_skills", "value": "Perl"},
    {"op": "move", "path": "current_projects", "match": {"project_name": "Recon"},
     "to": "previous_projects", "evidence": "Recon is done"},
])
async def test_corrections_and_withdrawals_without_user_evidence_write_nothing(
    install_llm, operation
):
    existing = summary_with(technical_skills=["Perl"],
                            current_projects=[{"project_name": "Recon"}],
                            team_structure={"manager": "Hemang"})
    llm = install_llm(ops(operation))
    service, oracle = make_service(deepcopy(existing))

    message = "Can you summarise the Recon design doc for me?"
    assert await service.update_from_turn(LOGIN, message, AI) is False
    assert len(llm.calls) == 1
    assert oracle.upserts == []
    assert oracle.existing == existing


@pytest.mark.parametrize("operations", [
    [{"op": "set", "path": "profile.hobby", "value": "chess", "evidence": "I lead"}],
    [{"op": "add", "path": "profile.notes", "value": "Call me on +91 98765 43210"}],
    [{"op": "add", "path": "team_structure.teammates",
      "value": {"name": "Priya", "email": "priya@corp.example"}}],
    [{"op": "set", "path": "profile.login_id", "value": "other", "evidence": "I lead"}],
    [{"op": "add", "path": "technical_skills", "value": "Python"},
     {"op": "add", "path": "profile", "value": {"name": "x"}}],
    [{"op": "add", "path": "profile.designation", "value": "Architect"}],
    ["add python"],
])
async def test_invalid_operations_write_nothing(install_llm, operations):
    existing = summary_with(profile={"designation": "Senior Data Engineer"})
    install_llm(json.dumps({"operations": operations}))
    service, oracle = make_service(deepcopy(existing))

    assert await service.update_from_turn(LOGIN, HUMAN, AI) is False
    assert oracle.upserts == []
    assert oracle.existing == existing


@pytest.mark.parametrize("response", [
    ops(),
    ops({"op": "add", "path": "technical_skills", "value": ["python"]}),
    ops({"op": "remove", "path": "profile.timezone", "evidence": "I lead"}),
])
async def test_responses_that_change_nothing_write_nothing(install_llm, response):
    existing = summary_with(technical_skills=["Python"])
    install_llm(response)
    service, oracle = make_service(deepcopy(existing))

    assert await service.update_from_turn(LOGIN, HUMAN, AI) is False
    assert oracle.upserts == []


async def test_full_summary_response_is_no_longer_accepted(install_llm):
    install_llm(json.dumps(summary_with(technical_skills=["Python"])))
    service, oracle = make_service()

    assert await service.update_from_turn(LOGIN, HUMAN, AI) is False
    assert oracle.upserts == []


async def test_thinking_and_fenced_responses_are_still_parsed(install_llm):
    response = ops({"op": "add", "path": "technical_skills", "value": "Python"})
    install_llm("<think>reasoning</think>```json\n" + response + "\n```")
    service, oracle = make_service()

    assert await service.update_from_turn(LOGIN, HUMAN, AI) is True
    assert oracle.upserts[0]["summary_json"]["technical_skills"] == ["Python"]


async def test_login_id_is_always_the_applications(install_llm):
    install_llm(ops({"op": "add", "path": "profile.name", "value": "Sandip"}))
    service, oracle = make_service({"profile": {"login_id": "stale.id"}})

    assert await service.update_from_turn(LOGIN, HUMAN, AI) is True
    assert oracle.upserts[0]["summary_json"]["profile"] == {"login_id": LOGIN, "name": "Sandip"}


@pytest.mark.parametrize("response", [
    "I cannot produce JSON for this.",
    RuntimeError("model unavailable"),
])
async def test_failed_or_unparseable_response_writes_nothing(install_llm, response):
    llm = install_llm(response)
    service, oracle = make_service()

    assert await service.update_from_turn(LOGIN, HUMAN, AI) is False
    assert len(llm.calls) == (1 if isinstance(response, Exception) else 2)
    assert oracle.upserts == []


async def test_empty_message_makes_no_llm_call(install_llm):
    llm = install_llm()
    service, oracle = make_service()

    assert await service.update_from_turn(LOGIN, "   ", AI) is False
    assert llm.calls == []
    assert oracle.upserts == []


@pytest.mark.parametrize("bad", [
    ops({"op": "add", "field": "profile.name", "value": "Prayaas Nadge"}),
    ops({"op": "add", "value": "Prayaas Nadge"}),
    "",
])
async def test_malformed_profile_response_is_repaired_once(install_llm, bad):
    good = ops({"op": "add", "path": "profile.name", "value": "Prayaas Nadge"})
    llm = install_llm(bad, good)
    service, oracle = make_service()
    assert await service.update_from_turn(LOGIN, "My name is Prayaas Nadge", AI)
    assert len(llm.calls) == 2
    assert "Validation errors:" in llm.calls[1]["messages"][-1]["content"]
    assert oracle.upserts[0]["summary_json"]["profile"]["name"] == "Prayaas Nadge"


async def test_repair_does_not_bypass_evidence_checks(install_llm):
    llm = install_llm("", ops({"op": "set", "path": "profile.name", "value": "Other"}))
    service, oracle = make_service()
    assert not await service.update_from_turn(LOGIN, HUMAN, AI)
    assert len(llm.calls) == 2
    assert oracle.upserts == []


async def test_repair_is_bounded(install_llm):
    llm = install_llm("", "")
    service, oracle = make_service()
    assert not await service.update_from_turn(LOGIN, HUMAN, AI)
    assert len(llm.calls) == 2
    assert oracle.upserts == []


async def test_extracted_name_fallback_writes_oracle_without_redis():
    service, oracle = make_service()
    assert await service.update_from_profile_facts(LOGIN, [
        {"key": "full_name", "value": "Prayaas Nadge"},
        {"key": "role", "value": "AI Developer"},
        {"key": "company", "value": "NSE"},
    ])
    assert oracle.upserts[0]["summary_json"]["profile"] == {
        "login_id": LOGIN, "name": "Prayaas Nadge",
        "designation": "AI Developer", "company": "NSE",
    }


async def test_fact_fallback_preserves_existing_values_and_rejects_exclusions():
    service, oracle = make_service(summary_with(profile={"name": "Existing"}))
    assert await service.update_from_profile_facts(LOGIN, [
        {"key": "full_name", "value": "Other"},
        {"key": "date_of_birth", "value": "2000-01-01"},
        {"key": "skill_phone", "value": "Call +91 98765 43210"},
        {"key": "company", "value": "NSE"},
    ])
    stored = oracle.upserts[0]["summary_json"]
    assert stored["profile"]["name"] == "Existing"
    assert stored["profile"]["company"] == "NSE"
    assert "date_of_birth" not in stored["profile"]
    assert not stored["technical_skills"]


@pytest.mark.parametrize("updated, enabled, opted_in, temporary, fallback_expected", [
    (False, True, True, False, True),
    (True, True, True, False, False),
    (False, False, True, False, False),
    (False, True, False, False, False),
    (False, True, True, True, False),
])
async def test_ingest_fact_fallback_respects_profile_gates(
    updated, enabled, opted_in, temporary, fallback_expected
):
    from unittest.mock import AsyncMock
    from apex_backend.episodic_memory.memory_manager import MemoryManager

    manager = MemoryManager.__new__(MemoryManager)
    manager.config = SimpleNamespace(
        summary_enabled=enabled, semantic_search_enabled=True,
        memory_summarization_enabled=True, memory_gate_unanalyzed_attachments=True,
        memory_min_confidence_to_summarize=0.6,
    )
    manager._is_trivial_turn = lambda text: False
    manager._update_user_summary = AsyncMock(return_value=updated)
    facts = [{"key": "full_name", "value": "Prayaas Nadge"}]
    manager._extract_memory = AsyncMock(return_value={"profile_facts": facts})
    manager._store_extraction = AsyncMock()
    fallback = AsyncMock(return_value=True)
    manager.user_summary_service = SimpleNamespace(update_from_profile_facts=fallback)
    await manager._process_ingest({
        "login_id": LOGIN, "conversation_id": "conversation",
        "human_message": "My name is Prayaas Nadge", "ai_message": "Noted",
        "update_profile": opted_in, "temporary_chat": temporary,
    })
    assert fallback.await_count == int(fallback_expected)
    if fallback_expected:
        fallback.assert_awaited_once_with(
            login_id=LOGIN, profile_facts=facts, raise_on_oracle_failure=False)

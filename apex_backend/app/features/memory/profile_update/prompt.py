"""Prompt that asks the model for facts only.

The field list is generated from summary_registry, in a compact form: the
prompt must stay well below 8,192 characters, because the LLM client cuts a
system prompt to half of LLM_MAX_TOKENS (4096 on small deployments) and rules
that are cut do not exist for the model.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from app.features.memory.profile_update.facts import Refusal
from app.features.memory.summaries import summary_registry as reg

EXAMPLES: Tuple[Tuple[str, List[Dict[str, Any]]], ...] = (
    ("I have a new manager now. Her name is Anita.",
     [{"field": "team_structure.manager", "value": "Anita", "intent": "change",
       "quote": "I have a new manager now. Her name is Anita"}]),
    ("my manager's name is not Hemang, its Anita",
     [{"field": "team_structure.manager", "value": "Anita", "old_value": "Hemang",
       "intent": "correction", "quote": "my manager's name is not Hemang, its Anita"}]),
    ("I've joined TCS as a Lead. I no longer use Perl.",
     [{"field": "profile.company", "value": "TCS", "intent": "change",
       "quote": "I've joined TCS as a Lead"},
      {"field": "profile.designation", "value": "Lead", "intent": "change",
       "quote": "I've joined TCS as a Lead"},
      {"field": "technical_skills", "value": ["Perl"], "intent": "withdraw",
       "quote": "I no longer use Perl"}]),
    ("On Apex I'm the tech lead. We finished Recon.",
     [{"field": "current_projects", "value": {"project_name": "Apex", "user_role": "Tech lead"},
       "intent": "state", "quote": "On Apex I'm the tech lead"},
      {"field": "previous_projects", "value": {"project_name": "Recon", "status": "completed"},
       "intent": "change", "quote": "We finished Recon"}]),
    ("I might move to Pune. Can you explain Kafka?", []),
)

# Fields whose names do not say enough. The rest are listed by name only.
_HINTS: Mapping[str, str] = {
    "profile.designation": "current job title",
    "profile.company": "current employer",
    "profile.location": "city or country of work",
    "technical_skills": "tools and languages the user knows",
    "response_preferences.length": "concise, balanced or detailed",
    "current_projects": "work being done now",
    "previous_projects": "finished or left",
    "professional_experience.domain_expertise": "business areas, not technologies",
    "professional_experience.employment_history": "past employers",
    "professional_experience.years_of_experience": "total years",
    "team_structure.manager": "direct manager's name",
    "team_structure.team": "the user's immediate team",
    "constraints": "lasting limits set by the organisation",
    "professional_goals": "what the user wants to reach",
    reg.FALLBACK_SECTION: "lasting work facts that fit nowhere else",
}


def _render_fields() -> str:
    lines = []
    for spec in reg.iter_fields():
        if (not spec.model_writable or spec.mirror_of or spec.status == reg.LEGACY
                or spec.is_item_field or spec.types == (reg.OBJECT,)):
            continue
        text = spec.path
        if spec.item_types == (reg.OBJECT,):
            keys = [reg.FIELDS[c].name + ("*" if reg.FIELDS[c].identity else "")
                    for c in reg.CHILDREN[spec.path]]
            text += " {" + ", ".join(keys) + "}"
        elif reg.ARRAY in spec.types:
            text += " [list]"
        if spec.path in _HINTS:
            text += ": " + _HINTS[spec.path]
        lines.append("- " + text)
    return "\n".join(lines)


def _render_examples() -> str:
    return "\n".join(
        f"User: {text}\n" + json.dumps({"facts": facts}, ensure_ascii=False, separators=(",", ":"))
        for text, facts in EXAMPLES)


def build_system_prompt() -> str:
    return (
        "You read one chat message and list the facts the USER states about their own "
        "work life. Another program decides how to store them. Return exactly one JSON "
        'object and nothing else: {"facts":[...]}. Return {"facts":[]} when there are none.\n\n'
        "Each fact:\n"
        '{"field":"<a field below>","value":...,"intent":"state|correction|change|withdraw",'
        '"old_value":"...","quote":"..."}\n'
        "- intent: state = the user mentions it; correction = the stored value was wrong; "
        "change = it was right and is different now; withdraw = no longer true, value is "
        "what to remove.\n"
        "- old_value: only when the user names the old value.\n"
        "- quote: the user's own words that state the fact, copied exactly.\n"
        "- value: in the user's words. Copy names exactly; never expand or complete them.\n\n"
        "Rules:\n"
        "1. Report every clear statement, also when stored_profile holds a different value. "
        "That is how the profile stays up to date.\n"
        "2. Use only the User message. previous_exchange only explains words such as "
        "\"she\", \"it\" or \"yes\". Never take facts from the Assistant.\n"
        "3. Skip guesses and plans (\"might\", \"maybe\", \"I think\"), questions, one-off "
        "requests, made-up stories, pasted text by others, and facts about other people. "
        "Plans may be professional_goals.\n"
        "4. Skip leave, health, family, contact details, identity numbers and passwords.\n"
        "5. A role on one project is that project's user_role, not profile.designation.\n"
        "6. For a project, person or other record, value is an object with the changed keys "
        "and the name (marked *). Use the name in stored_profile when it is the same one. "
        "project_name is a short name, never a sentence.\n"
        "7. A finished or left project goes to previous_projects.\n"
        "8. Use notes or additional_information only when no field fits.\n\n"
        "Fields:\n"
        f"{_render_fields()}\n\n"
        "Examples:\n"
        f"{_render_examples()}"
    )


SYSTEM_PROMPT = build_system_prompt()


def _without_empty(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned = {k: _without_empty(v) for k, v in value.items()}
        return {k: v for k, v in cleaned.items() if v not in (None, "", [], {})}
    if isinstance(value, list):
        return [v for v in map(_without_empty, value) if v not in (None, "", [], {})]
    return value


def build_messages(profile: Mapping[str, Any], message: str, answer: str,
                   previous: Optional[Mapping[str, str]]) -> List[Dict[str, str]]:
    parts = ["stored_profile: " + json.dumps(_without_empty(dict(profile)), ensure_ascii=False,
                                             separators=(",", ":"))]
    if previous:
        parts.append("previous_exchange: " + json.dumps(dict(previous), ensure_ascii=False))
    parts.append(f"User: {message}")
    # The reply helps only to understand the message; its facts are never used.
    parts.append(f"Assistant (context only): {answer[:500]}")
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "\n\n".join(parts)}]


_REPAIR = {
    "invalid_format": "wrong shape or intent",
    "unknown_field": "field is not in the list",
    "invalid_value": "value has the wrong type or is empty",
    "not_in_message": "the User message does not contain this value or quote",
}


def repair_request(refused: Sequence[Refusal]) -> str:
    """Second and last request: only the refused facts, with the reason."""
    if not refused:
        return ('That was not valid. Reply again with only {"facts":[...]}, using the '
                "original User message.")
    problems = [{"fact": r.raw, "problem": _REPAIR.get(r.reason, r.reason)} for r in refused]
    return (
        "These facts were refused. Using the original User message only, return "
        '{"facts":[...]} with corrected versions of them. Leave out any fact the User did '
        "not state; never invent a value or quote.\n"
        + json.dumps(problems, ensure_ascii=False, default=str)[:4000]
    )

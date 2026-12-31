"""User profile summary stored in EM_USER_SUMMARY.

This is the previous backend's profile path, kept in one module so it can be
turned off without touching persona-fact storage.

Set SUMMARY_ENABLED=false to stop reading and writing this table. Chat then
uses EM_PERSONA_FACTS again. Removing this module plus the call sites marked
USER SUMMARY in memory_manager.py reverts the integration.

Flow, matching the previous backend:
  1. Before a reply, persona facts come from Redis, then the session summary,
     then the latest EM_USER_SUMMARY row.
  2. After a remembered turn, one model call returns incremental operations
     for the turn; summary_updates validates and applies them to the stored
     JSON (see UserSummaryService.update_from_turn).
  3. After the user has been idle, that JSON is inserted as the next version
     in EM_USER_SUMMARY.

With SUMMARY_HYBRID_ENABLED=true (off by default) steps 1-3 keep the same
extraction and validation, but the profile is read Redis-first and updates
are committed to Redis, then written to Oracle in the background by
summary_store.HybridProfileStore. See that module for rollback notes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple

from app.features.memory.summaries import summary_registry as _registry
from app.features.memory.summaries import summary_updates as _updates

logger = logging.getLogger(__name__)

# Operations that change or drop stored information. Each must carry
# "evidence": words copied from the User message that state the change.
_EVIDENCE_OPERATIONS = frozenset({_updates.OP_SET, _updates.OP_REMOVE, _updates.OP_MOVE})
_EVIDENCE_MIN_CHARS = 3
_EVIDENCE_QUOTES = re.compile(r"[\"'`\u2018\u2019\u201c\u201d]")

# Worked examples rendered into the prompt. Tests apply each one with
# summary_updates, so they always stay valid updates.
_OPERATION_EXAMPLES: Tuple[Tuple[str, Dict[str, Any]], ...] = (
    ("I'm a data engineer at BGN and mostly work in Python and Kafka.",
     {"operations": [
         {"op": "add", "path": "profile.designation", "value": "Data Engineer"},
         {"op": "add", "path": "profile.company", "value": "BGN"},
         {"op": "add", "path": "technical_skills", "value": ["Python", "Kafka"]},
     ]}),
    ("On Apex I'm the tech lead, and it runs on Redis.",
     {"operations": [
         {"op": "add", "path": "current_projects", "value": {
             "project_name": "Apex", "user_role": "Tech lead", "technologies": ["Redis"]}},
     ]}),
    ("Correction: my manager is now Anita Rao, not Hemang.",
     {"operations": [
         {"op": "set", "path": "team_structure.manager", "value": "Anita Rao",
          "evidence": "my manager is now Anita Rao, not Hemang"},
     ]}),
    ("I no longer use Perl, and we wrapped up the Recon project last month.",
     {"operations": [
         {"op": "remove", "path": "technical_skills", "value": "Perl",
          "evidence": "I no longer use Perl"},
         {"op": "move", "path": "current_projects", "match": {"project_name": "Recon"},
          "to": "previous_projects",
          "evidence": "we wrapped up the Recon project last month"},
         {"op": "set", "path": "previous_projects[].status",
          "match": {"project_name": "Recon"}, "value": "completed",
          "evidence": "we wrapped up the Recon project last month"},
     ]}),
    ("Customer data can't leave India, and I mentor two junior engineers.",
     {"operations": [
         {"op": "add", "path": "constraints", "value": "Customer data cannot leave India"},
         {"op": "add", "path": "professional_experience.notes",
          "value": "Mentors two junior engineers"},
     ]}),
    ("Thanks, that helps!", {"operations": []}),
)


def _render_operation_examples() -> str:
    lines = []
    for user_text, response in _OPERATION_EXAMPLES:
        lines.append(f"User: {json.dumps(user_text, ensure_ascii=False)}")
        lines.append(
            "Response: " + json.dumps(response, ensure_ascii=False, separators=(",", ":"))
        )
    return "\n".join(lines)


def _build_summary_merge_system_prompt() -> str:
    """System prompt for the summary-update call.

    The model returns incremental operations ({"operations": [...]}) that
    summary_updates validates and applies. Field definitions, overlap,
    fallback, exclusion and legacy-key rules are generated from
    summary_registry.
    """
    return (
        "You are a user-profile updater. Return exactly one valid JSON object "
        "and nothing else. Do not return Markdown, code fences, explanations, "
        "or comments.\n\n"
        "You receive existing_summary, the user's stored professional profile, and "
        "one conversation turn containing User and Assistant messages. Identify "
        "every durable professional fact that the USER explicitly states or "
        "confirms in this turn about their professional identity, work, skills, "
        "preferences, projects, experience, team, constraints, or goals, and "
        "return only the changes it makes to existing_summary as operations. Do "
        "not return the summary itself. Ignore greetings, questions, temporary "
        "details, and anything only the Assistant said.\n\n"
        "Response format:\n"
        '{"operations":[{"op":"add|set|remove|move","path":"<registered path>",'
        '"value":...,"match":{...},"to":"...","evidence":"..."}]}\n'
        "Include only the fields an operation needs. Return "
        '{"operations":[]} when the turn adds, corrects or withdraws nothing.\n\n'
        "Operations:\n"
        "- add: new information. Never overwrites: list values are appended "
        "without duplicates, an empty field is filled, and an object-array item "
        "is merged into the existing item with the same identity. Use add for "
        "anything existing_summary does not hold yet.\n"
        "- set: a correction or replacement of information existing_summary already "
        "holds. A text or number field is replaced; a text list is replaced as a "
        "whole. With match on an object array, value holds only the fields to "
        "change.\n"
        "- remove: an explicit withdrawal. Without value the field, or the matched "
        "item, is withdrawn; with value only those list values are withdrawn.\n"
        "- move: moves a project, with all its fields, between current_projects "
        "and previous_projects. Needs match and to.\n\n"
        "Operation fields:\n"
        "- path: a registered path below. \"[]\" marks each item of an array.\n"
        "- value: required for add and set. Its type must be one the path accepts.\n"
        "- match: the identity fields of one item, written exactly as in "
        "existing_summary. Required for paths containing \"[]\" and for set, "
        "remove and move on an object array.\n"
        "- to: only for move: the other project section.\n"
        "- evidence: required for set, remove and move: the exact words from the "
        "User message that state the correction, withdrawal or completion. "
        "Operations without matching evidence are rejected.\n\n"
        "Examples:\n"
        f"{_render_operation_examples()}\n\n"
        "Sections of the stored profile:\n"
        f"{_registry.render_structure_json()}\n\n"
        "Registered JSON paths. Classify every relevant fact by its meaning and "
        "use only the registered path whose definition matches.\n"
        f"{_registry.render_field_definitions()}\n\n"
        "Value formats:\n"
        f"{_registry.render_format_legend()}\n\n"
        "Overlapping meanings:\n"
        f"{_registry.render_overlap_rules()}\n\n"
        "When no registered path fits, in this order:\n"
        f"{_registry.render_fallback_rules()}\n\n"
        "Excluded information. Never store it, even when the user provides it:\n"
        f"{_registry.render_exclusion_rules()}\n\n"
        "Legacy keys that may appear in existing_summary, with the registered "
        "path they mean. Never write them; write the registered path:\n"
        f"{_registry.render_legacy_aliases()}\n\n"
        "Rules:\n"
        "1. Use only registered paths. Never invent new JSON keys. When no "
        "registered path fits, add the fact to the section's notes, otherwise "
        "to additional_information.\n"
        "2. Use add for new information. Use set only when the User explicitly "
        "corrects or replaces something, remove only when the User explicitly "
        "withdraws it, and move only when the User says a project ended or "
        "restarted.\n"
        "3. Every set, remove and move needs evidence copied word for word from "
        "the User message. Never base a correction or withdrawal on the "
        "Assistant message or on a guess.\n"
        "4. Check existing_summary first: do not add what it already holds, and "
        "write match values exactly as the item's identity appears there.\n"
        "5. Follow the overlapping-meaning rules to choose between close fields.\n"
        "6. Never write profile.login_id or the professional_experience manager "
        "copies; the application keeps them and any legacy keys in step.\n"
        "7. Never store excluded information.\n"
        "8. Keep values concise and in the User's terms. One fact per list item.\n"
        "9. If the turn contains no new, corrected or withdrawn professional fact, "
        'return {"operations":[]}.'
    )


_SUMMARY_MERGE_SYSTEM_PROMPT = _build_summary_merge_system_prompt()

_SUMMARY_KEY_MAP = {
    "profile.login_id": ("profile_login_id", "personal_details"),
    "profile.name": ("profile_name", "personal_details"),
    "profile.designation": ("profile_designation", "personal_details"),
    "profile.department": ("profile_department", "personal_details"),
    "profile.location": ("profile_location", "personal_details"),
}

_DEFAULT_SUMMARY: Dict[str, Any] = {
    "profile": {},
    "technical_skills": [],
    "technical_preferences": {},
    "response_preferences": {},
    "current_projects": [],
    "previous_projects": [],
    "professional_experience": {},
    "team_structure": {},
    "constraints": [],
    "professional_goals": [],
}

_LEGACY_SUMMARY_KEYS = {
    "Name": ("profile", "name"),
    "GeneralProfile": ("profile", "general_profile"),
    "Preference": ("response_preferences", "general"),
    "TechnicalPreference": ("technical_preferences", "general"),
    "CurrentWork": ("current_projects", None),
    "WorkHistory": ("previous_projects", None),
}


def _strip_model_thinking(raw: str) -> str:
    """Remove thinking wrappers and a leading json fence from a model reply."""
    text = (raw or "").strip()
    if not text:
        return ""
    text = re.sub(
        r"<think>.*?</think>",
        "",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(r"</?think>", "", text, flags=re.IGNORECASE)
    close_match = None
    for match in re.finditer(r"</[^>]*think[^>]*>", text, flags=re.IGNORECASE):
        close_match = match
    if close_match:
        text = text[close_match.end():].strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text[:4].lower() == "json":
            text = text[4:]
        text = text.strip()
    return text.strip()


def _empty_summary() -> Dict[str, Any]:
    return deepcopy(_DEFAULT_SUMMARY)


def _normalize_summary(summary: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize legacy summaries while preserving arbitrary new fields."""
    normalized = _empty_summary()
    for key, value in summary.items():
        legacy_target = _LEGACY_SUMMARY_KEYS.get(str(key))
        if legacy_target:
            parent, child = legacy_target
            if child is None:
                if value not in (None, "", [], {}):
                    normalized[parent] = value if isinstance(value, list) else [value]
            else:
                if isinstance(normalized[parent], dict):
                    normalized[parent][child] = value
            continue

        if key in normalized and isinstance(normalized[key], dict) and isinstance(value, dict):
            normalized[key].update(value)
        else:
            normalized[key] = value
    return normalized


def _set_summary_value(target: Dict[str, Any], key: str, value: Any) -> bool:
    """Set one summary field and report whether its value changed."""
    if target.get(key) == value:
        return False
    target[key] = value
    return True


def _append_summary_value(target: List[Any], value: Any) -> bool:
    """Append a value once, using case-insensitive matching for strings."""
    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            return False
        if any(
            isinstance(existing, str) and existing.casefold() == normalized.casefold()
            for existing in target
        ):
            return False
        target.append(normalized)
        return True
    if value in target:
        return False
    target.append(value)
    return True


def _replace_nested_summary_values(
    value: Any,
    keys: set[str],
    replacement: Any,
) -> bool:
    """Replace stale values for a corrected field in nested summary data."""
    changed = False
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key).casefold() in keys:
                if value[key] != replacement:
                    value[key] = replacement
                    changed = True
            else:
                changed |= _replace_nested_summary_values(nested, keys, replacement)
    elif isinstance(value, list):
        for item in value:
            changed |= _replace_nested_summary_values(item, keys, replacement)
    return changed


def _merge_profile_facts_into_summary(
    summary: Dict[str, Any],
    profile_facts: List[Dict[str, Any]],
) -> Tuple[Dict[str, Any], bool]:
    """Apply extracted user facts to the typed summary without another LLM call.

    Persona facts and the typed user summary are persisted by different legacy
    paths.  Keeping this deterministic bridge makes a successfully extracted
    fact visible in both stores, even when the optional summary-merge LLM call
    fails or returns malformed JSON.
    """
    updated = _normalize_summary(summary)
    changed = False

    profile = updated.setdefault("profile", {})
    experience = updated.setdefault("professional_experience", {})
    team = updated.setdefault("team_structure", {})
    current_projects = updated.setdefault("current_projects", [])
    technical_skills = updated.setdefault("technical_skills", [])
    constraints = updated.setdefault("constraints", [])
    goals = updated.setdefault("professional_goals", [])
    if not isinstance(profile, dict):
        profile = updated["profile"] = {}
    if not isinstance(experience, dict):
        experience = updated["professional_experience"] = {}
    if not isinstance(team, dict):
        team = updated["team_structure"] = {}
    if not isinstance(current_projects, list):
        current_projects = updated["current_projects"] = []
    if not isinstance(technical_skills, list):
        technical_skills = updated["technical_skills"] = []
    if not isinstance(constraints, list):
        constraints = updated["constraints"] = []
    if not isinstance(goals, list):
        goals = updated["professional_goals"] = []

    profile_fields = {
        "full_name": "name",
        "name": "name",
        "profile_name": "name",
        "role": "designation",
        "designation": "designation",
        "title": "designation",
        "company": "company",
        "department": "department",
        "location": "location",
    }

    for fact in profile_facts:
        if not isinstance(fact, dict):
            continue
        raw_key = str(fact.get("key") or "").strip()
        value = fact.get("value")
        key = raw_key.casefold()
        category = str(fact.get("category") or "").casefold().strip()
        if not key or value in (None, "", [], {}):
            continue

        if key in profile_fields:
            changed |= _set_summary_value(profile, profile_fields[key], value)
            continue

        if key in {"manager", "manager_name", "reporting_manager", "boss"}:
            changed |= _replace_nested_summary_values(
                experience, {"manager", "manager_name"}, value
            )
            changed |= _replace_nested_summary_values(
                team, {"manager", "manager_name"}, value
            )
            changed |= _set_summary_value(experience, "manager", value)
            changed |= _set_summary_value(team, "manager", value)
            continue

        if key in {"manager_role", "manager_designation"}:
            changed |= _replace_nested_summary_values(
                experience, {"manager_role", "manager_designation"}, value
            )
            changed |= _replace_nested_summary_values(
                team, {"manager_role", "manager_designation"}, value
            )
            changed |= _set_summary_value(experience, "manager_role", value)
            changed |= _set_summary_value(team, "manager_role", value)
            continue

        if key in {"team", "team_name", "department_team"}:
            changed |= _set_summary_value(team, "team", value)
            continue

        if key in {"ai_experience_years", "years_of_experience", "experience_years"}:
            changed |= _set_summary_value(experience, key, value)
            continue

        if key.startswith("project_") or key in {"project", "project_name", "current_project"}:
            project_name = str(value).strip()
            if project_name:
                matching_project = next(
                    (
                        item for item in current_projects
                        if isinstance(item, dict)
                        and str(item.get("project_name") or "").casefold()
                        == project_name.casefold()
                    ),
                    None,
                )
                if matching_project is None:
                    current_projects.append({"project_name": project_name})
                    changed = True
            continue

        if (
            key.startswith(("skill_", "technology_", "tech_"))
            or category in {"tech_stack", "expertise_areas"}
        ):
            changed |= _append_summary_value(technical_skills, value)
            continue

        if key.startswith("goal_") or category in {"professional_goals", "goals"}:
            changed |= _append_summary_value(goals, value)
            continue

        if key.startswith("constraint_") or category == "constraints":
            changed |= _append_summary_value(constraints, value)
            continue

        if category == "personal_details":
            changed |= _set_summary_value(profile, key, value)
        elif category in {"work_contacts", "work_style"}:
            changed |= _set_summary_value(experience, key, value)
        elif category == "projects":
            project_name = str(value).strip()
            if project_name and not any(
                isinstance(item, dict)
                and str(item.get("project_name") or "").casefold()
                == project_name.casefold()
                for item in current_projects
            ):
                current_projects.append({"project_name": project_name})
                changed = True
        elif category == "preferences":
            preferences = updated.setdefault("technical_preferences", {})
            if not isinstance(preferences, dict):
                preferences = updated["technical_preferences"] = {}
            changed |= _set_summary_value(preferences, key, value)
        else:
            # Preserve useful facts that do not fit the standard schema under
            # a descriptive profile field instead of silently dropping them.
            changed |= _set_summary_value(profile, key, value)

    return updated, changed


def _balanced_json_objects(text: str):
    """Yield every balanced {...} substring, outermost first, in text order."""
    for start, char in enumerate(text):
        if char != "{":
            continue
        depth = 0
        in_str = False
        escape = False
        for index in range(start, len(text)):
            current = text[index]
            if in_str:
                if escape:
                    escape = False
                elif current == "\\":
                    escape = True
                elif current == '"':
                    in_str = False
                continue
            if current == '"':
                in_str = True
            elif current == "{":
                depth += 1
            elif current == "}":
                depth -= 1
                if depth == 0:
                    yield text[start : index + 1]
                    break


def parse_operations_json(raw: str) -> Optional[Dict[str, Any]]:
    """Parse the update model's {"operations": [...]} object.

    Accepts thinking wrappers, a json code fence, or prose around the object.
    Returns None when no JSON object with an "operations" key is found.
    """
    text = _strip_model_thinking(raw)
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict):
        return data if "operations" in data else None
    for candidate in _balanced_json_objects(text):
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and "operations" in data:
            return data
    return None


def _normalize_evidence(text: str) -> str:
    text = _EVIDENCE_QUOTES.sub("", text).casefold()
    return " ".join(text.split()).strip(" .,;:!?")


def prepare_operations(
    data: Dict[str, Any], user_message: str
) -> Tuple[Optional[List[Any]], List[str]]:
    """Check the model's operations against the User message.

    Returns (operations, problems). Operations are returned without their
    "evidence" field, ready for summary_updates. Every set, remove and move
    must quote evidence found in the User message (ignoring case, quotes,
    spacing and surrounding punctuation). Any problem rejects the response.
    """
    if not isinstance(data, dict) or set(data) != {"operations"}:
        return None, ['response must be exactly {"operations": [...]}']
    operations = data["operations"]
    if not isinstance(operations, list):
        return None, ["operations must be a list"]

    haystack = _normalize_evidence(user_message or "")
    prepared: List[Any] = []
    problems: List[str] = []
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            prepared.append(operation)  # summary_updates reports it
            continue
        operation = dict(operation)
        evidence = operation.pop("evidence", None)
        if operation.get("op") in _EVIDENCE_OPERATIONS:
            needle = _normalize_evidence(evidence) if isinstance(evidence, str) else ""
            if len(needle) < _EVIDENCE_MIN_CHARS:
                problems.append(
                    f"operation {index}: {operation.get('op')} needs evidence from the User message"
                )
            elif needle not in haystack:
                problems.append(
                    f"operation {index}: evidence {evidence!r} is not in the User message"
                )
        prepared.append(operation)
    return prepared, problems


def parse_summary_json(raw: str) -> Optional[Dict[str, Any]]:
    """Parse the merge model's JSON, including a JSON object wrapped in prose."""
    text = _strip_model_thinking(raw)
    if not text:
        return None

    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return _normalize_summary(data)
    except json.JSONDecodeError:
        pass

    starts = [index for index, char in enumerate(text) if char == "{"]
    for start in reversed(starts):
        depth = 0
        in_str = False
        escape = False
        for index in range(start, len(text)):
            char = text[index]
            if in_str:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_str = False
                continue
            if char == '"':
                in_str = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : index + 1]
                    try:
                        data = json.loads(candidate)
                    except json.JSONDecodeError:
                        break
                    if isinstance(data, dict):
                        return _normalize_summary(data)
                    break
    return None


def _fact_category(path: str) -> str:
    root = path.split(".", 1)[0]
    if root == "profile" or root.startswith("profile_"):
        return "personal_details"
    if root == "technical_skills" or root.startswith("technical_skills_"):
        return "tech_stack"
    if root in {"technical_preferences", "response_preferences"} or root.startswith(
        ("technical_preferences_", "response_preferences_")
    ):
        return "preferences"
    if root in {"current_projects", "previous_projects"} or root.startswith(
        ("current_projects_", "previous_projects_")
    ):
        return "projects"
    if root == "professional_experience" or root.startswith("professional_experience_"):
        return "expertise_areas"
    if root == "team_structure" or root.startswith("team_structure_"):
        return "work_contacts"
    return "other"


def _flatten_summary(value: Any, path: str) -> List[Dict[str, str]]:
    """Flatten typed summary JSON into compact persona facts for prompts."""
    if value is None or value == "":
        return []
    if isinstance(value, dict):
        facts: List[Dict[str, str]] = []
        for key, nested in value.items():
            nested_path = f"{path}.{key}" if path else str(key)
            facts.extend(_flatten_summary(nested, nested_path))
        return facts
    if isinstance(value, list):
        if not value:
            return []
        if all(not isinstance(item, (dict, list)) for item in value):
            text = ", ".join(str(item) for item in value if item not in (None, ""))
            return ([{"key": path.replace(".", "_"), "value": text,
                      "category": _fact_category(path)}] if text else [])
        facts = []
        for index, item in enumerate(value):
            facts.extend(_flatten_summary(item, f"{path}_{index}"))
        return facts

    text = str(value).strip()
    if not text:
        return []
    key = path.replace(".", "_")
    mapped = _SUMMARY_KEY_MAP.get(path)
    if mapped:
        key, category = mapped
    else:
        category = _fact_category(path)
    return [{"key": key, "value": text, "category": category}]


def summary_to_persona_facts(summary: Dict[str, Any]) -> List[Dict[str, str]]:
    """Flatten a session summary into the persona-fact list chat already injects."""
    return _flatten_summary(summary, "")


def summary_to_text(summary: Dict[str, Any]) -> str:
    """Create a concise resume-style paragraph beside SUMMARY_JSON."""
    def clean(value: Any) -> str:
        return str(value).strip() if value not in (None, "") else ""

    def values(value: Any, keys: Optional[set[str]] = None) -> List[str]:
        """Collect scalar values from nested summary data without JSON syntax."""
        if isinstance(value, dict):
            result: List[str] = []
            for key, nested in value.items():
                if keys is None or key in keys:
                    result.extend(values(nested, keys))
                elif isinstance(nested, (dict, list)):
                    result.extend(values(nested, keys))
            return result
        if isinstance(value, list):
            result = []
            for item in value:
                result.extend(values(item, keys))
            return result
        text = clean(value)
        return [text] if text else []

    def unique(items: List[str]) -> List[str]:
        result: List[str] = []
        seen = set()
        for item in items:
            normalized = item.casefold()
            if normalized not in seen:
                seen.add(normalized)
                result.append(item)
        return result

    profile = summary.get("profile")
    profile = profile if isinstance(profile, dict) else {}
    name = clean(profile.get("name")) or "The user"
    designation = clean(profile.get("designation"))
    company = clean(profile.get("company"))
    department = clean(profile.get("department"))
    location = clean(profile.get("location"))

    if designation:
        article = "an" if designation[:1].lower() in "aeiou" else "a"
        role_phrase = f"{article} {designation}"
    else:
        role_phrase = "a professional"
    identity = f"{name} is {role_phrase}"
    if company:
        identity += f" at {company}"
    if department:
        identity += f" in the {department} department"
    if location:
        identity += f", based in {location}"
    sentences = [identity + "."]

    skills = unique(values(summary.get("technical_skills")))
    if skills:
        sentences.append(f"Their technical expertise includes {', '.join(skills)}.")

    preferences = summary.get("technical_preferences")
    if isinstance(preferences, dict):
        preference_parts = []
        for key, value in preferences.items():
            text = clean(value)
            if text and not isinstance(value, (dict, list)):
                preference_parts.append(
                    f"{str(key).replace('_', ' ')} is {text}"
                )
        if preference_parts:
            sentences.append("Their technical preferences include " +
                             ", ".join(preference_parts) + ".")

    current_projects = summary.get("current_projects")
    project_names = []
    if isinstance(current_projects, list):
        for project in current_projects:
            if isinstance(project, dict):
                project_name = clean(project.get("project_name"))
                if project_name:
                    project_names.append(project_name)
    if project_names:
        sentences.append(
            f"They are currently working on {', '.join(unique(project_names))}."
        )

    experience_keys = {
        "role", "designation", "title", "company", "team", "department",
        "manager", "manager_role", "ai_experience_years", "years_of_experience",
    }
    experience = unique(values(summary.get("professional_experience"), experience_keys))
    experience = [item for item in experience if item.casefold() not in {
        value.casefold() for value in (designation, company, department) if value
    }]
    if experience:
        sentences.append(
            f"Their professional experience also includes {', '.join(experience)}."
        )

    goals = unique(values(summary.get("professional_goals")))
    if goals:
        sentences.append(f"Their professional goals include {', '.join(goals)}.")

    return " ".join(sentences)


def _nonempty_facts(facts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        fact for fact in facts
        if str(fact.get("key") or "").strip() and str(fact.get("value") or "").strip()
    ]


class ProfileOracleUnavailable(Exception):
    """Oracle could not be reached to read or write the profile (hybrid store off).

    Raised with raise_on_oracle_failure=True so the caller can queue the
    write until Oracle is back (oracle_retry_queue.py). operations is set
    when the validated changes were already worked out (only the write
    failed): the retry applies them without another model call. A write
    Oracle refused for its data is not raised: it is logged, as before.
    """

    def __init__(self, message: str, operations: Optional[List[Dict[str, Any]]] = None):
        super().__init__(message)
        self.operations = operations


def _oracle_unreachable(exc: BaseException) -> bool:
    from app.features.memory.stores.oracle_retry_queue import is_oracle_unreachable

    return is_oracle_unreachable(exc)


class UserSummaryService:
    """Redis session summary plus EM_USER_SUMMARY persistence."""

    def __init__(self, config: Any, oracle_dal: Any) -> None:
        self.config = config
        self.oracle_dal = oracle_dal
        self._hybrid_store: Any = None

    @property
    def hybrid_enabled(self) -> bool:
        """True when SUMMARY_HYBRID_ENABLED is on (and summaries are on)."""
        return bool(getattr(self.config, "summary_enabled", True)) and bool(
            getattr(self.config, "summary_hybrid_enabled", False)
        )

    @property
    def hybrid_store(self) -> Any:
        """The Redis + Oracle profile store, created on first use."""
        if self._hybrid_store is None:
            from app.features.memory.summaries.summary_store import HybridProfileStore

            self._hybrid_store = HybridProfileStore.from_config(
                self.config,
                oracle_dal=self.oracle_dal,
                redis_factory=self._redis,
                to_text=summary_to_text,
            )
        return self._hybrid_store

    async def get_latest_persona_facts(self, login_id: str) -> List[Dict[str, Any]]:
        """Prompt facts from the latest profile (hybrid store only).

        Reads the profile Redis-first, so updates not yet written to Oracle
        are included. The old persona_facts: cache is not used. Falls back
        to the Oracle row when the profile is missing, unreadable or has no
        facts (that path also covers rows with SUMMARY_TEXT only).
        """
        from app.features.memory.stores.dal import _persona_facts_from_summary_row
        from app.features.memory.summaries.summary_store import ProfileStoreError

        try:
            loaded = await self.hybrid_store.load(login_id, tolerate_redis_error=True)
        except ProfileStoreError as exc:
            logger.warning(
                "[PERSONA FACTS] Hybrid profile read failed for login=%s: %s",
                login_id,
                exc,
            )
            loaded = None
        if loaded is not None and loaded.profile is not None:
            facts = _persona_facts_from_summary_row(loaded.profile)
            # A Redis copy is the latest profile even when withdrawals
            # emptied it; only an Oracle JSON without facts falls back.
            if facts or loaded.source == "redis":
                logger.info(
                    "[PERSONA FACTS] source=%s login=%s count=%d",
                    loaded.source,
                    login_id,
                    len(facts),
                )
                return facts
        return await self.oracle_dal.get_persona_facts_from_summary(login_id)

    def _redis(self) -> Any:
        from app.shared import redis_store

        return redis_store.get_redis()

    async def get_persona_facts(self, login_id: str) -> List[Dict[str, Any]]:
        """Load profile facts for every turn. Not similarity-gated.

        Order is the previous backend's order: cached persona facts, the
        unpersisted session summary, then the latest Oracle summary row.
        """
        try:
            cached = self._read_json(f"persona_facts:{login_id}")
            if isinstance(cached, list):
                facts = _nonempty_facts(cached)
                if facts:
                    logger.info(
                        "[PERSONA FACTS] Retrieved %d facts from Redis for login=%s",
                        len(facts),
                        login_id,
                    )
                    return facts[: self.config.memory_persona_max_facts]
        except Exception as exc:
            logger.debug(
                "[PERSONA FACTS] Redis retrieval failed for login=%s: %s "
                "(continuing to EM_USER_SUMMARY)",
                login_id,
                exc,
            )

        try:
            session_data = self._read_json(f"user_summary:{login_id}")
            if isinstance(session_data, dict) and session_data:
                session_facts = _nonempty_facts(summary_to_persona_facts(session_data))
                if session_facts:
                    logger.info(
                        "[PERSONA FACTS] Retrieved %d facts from session summary "
                        "Redis for login=%s",
                        len(session_facts),
                        login_id,
                    )
                    return session_facts[: self.config.memory_persona_max_facts]
        except Exception as exc:
            logger.debug(
                "[PERSONA FACTS] Session summary Redis read failed for login=%s: %s",
                login_id,
                exc,
            )

        try:
            logger.info(f"SUMMARY TABLE RETRIEVAL")
            summary_facts = await self.oracle_dal.get_persona_facts_from_summary(login_id)
            logger.info(summary_facts)
            if summary_facts:
                try:
                    self._write_json(
                        f"persona_facts:{login_id}",
                        summary_facts,
                        ttl_seconds=24 * 60 * 60,
                    )
                except Exception:
                    pass
                logger.info(
                    "[PERSONA FACTS] Retrieved %d facts from EM_USER_SUMMARY "
                    "for login=%s keys=%s",
                    len(summary_facts),
                    login_id,
                    [fact.get("key") for fact in summary_facts[:10]],
                )
                return summary_facts
        except Exception as exc:
            logger.warning(
                "[PERSONA FACTS] EM_USER_SUMMARY retrieval failed for login=%s: %s",
                login_id,
                exc,
            )

        logger.info(
            "[PERSONA FACTS] No data found in EM_USER_SUMMARY for login=%s",
            login_id,
        )
        return []

    async def update_from_turn(
        self,
        login_id: str,
        human_message: str,
        ai_message: str,
        raise_on_oracle_failure: bool = False,
        previous_exchange: Optional[Dict[str, str]] = None,
        extracted_facts: Optional[List[Dict[str, Any]]] = None,
    ) -> bool:
        """Apply this turn's profile changes to the stored summary.

        previous_exchange and extracted_facts are used only with
        PROFILE_SMART_UPDATE_ENABLED, which replaces everything below
        (memory/profile_update).

        raise_on_oracle_failure (hybrid store off): raise
        ProfileOracleUnavailable when Oracle cannot be reached to read or
        write the profile (before any model call when it is not connected),
        instead of returning False. The update is never worked out on an
        empty profile because the stored one could not be read.

        Runs after the user already has the reply. The model returns
        incremental operations ({"operations": [...]}); set, remove and move
        must quote evidence from the User message. summary_updates validates
        and applies them to the current EM_USER_SUMMARY JSON, which is written
        back only when the update is valid and changes something. A failed
        call or an invalid response leaves the stored summary unchanged.
        Malformed output is retried once with validation feedback.
        """
        if not human_message or not human_message.strip():
            return False

        from app.features.memory.config import profile_smart_update_enabled

        if profile_smart_update_enabled():
            from app.features.memory.profile_update.service import update_from_turn

            return await update_from_turn(
                self, login_id, human_message, ai_message,
                previous=previous_exchange,
                extracted_facts=extracted_facts,
                raise_on_oracle_failure=raise_on_oracle_failure,
            )

        hybrid = self.hybrid_enabled
        if hybrid:
            from app.features.memory.summaries.summary_store import ProfileStoreError

            # A read failure is not "no profile": skip this turn rather than
            # build on an empty summary (and before spending the model call).
            try:
                existing_summary = (await self.hybrid_store.load(login_id)).profile
            except ProfileStoreError as exc:
                logger.warning(
                    "[SESSION_SUMMARY] Profile read failed for login=%s; update skipped: %s",
                    login_id,
                    exc,
                )
                return False
        elif raise_on_oracle_failure:
            existing_summary = await self._read_profile_or_raise(login_id)
        else:
            existing_summary = await self._get_session_summary(login_id)
        if existing_summary is None:
            existing_summary = _empty_summary()
        else:
            existing_summary = _normalize_summary(existing_summary)
        existing_summary.setdefault("profile", {})["login_id"] = login_id

        max_chars = int(self.config.memory_extraction_max_chars)
        user_text = (human_message or "")[:max_chars]
        user_content = (
            f"existing_summary: {json.dumps(existing_summary, ensure_ascii=False)}\n\n"
            f"User: {user_text}\n"
            f"Assistant: {(ai_message or '')[:max_chars]}"
        )
        messages = [
            {"role": "system", "content": _SUMMARY_MERGE_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        from app.shared.llm import chat as llm_chat

        # Repair malformed output once, using the actual validation errors.
        # Both attempts pass the same evidence and registry checks.
        for attempt in range(2):
            try:
                raw = await asyncio.to_thread(
                    llm_chat, messages, 0.0, 2048, call_site="summary_merge",
                )
            except Exception as exc:
                logger.warning(
                    "[SESSION_SUMMARY] LLM merge call failed for login=%s: %s",
                    login_id, exc,
                )
                return False

            response = parse_operations_json(raw or "")
            problems = []
            if response is None:
                problems = ['response must be exactly {"operations": [...]}']
            else:
                operations, problems = prepare_operations(response, user_text)
                if problems:
                    # Do not ask the model to invent evidence for a correction.
                    logger.warning(
                        "[SESSION_SUMMARY] Rejected LLM operations for login=%s: %s",
                        login_id, problems,
                    )
                    return False
                if not operations:
                    logger.info(
                        "[SESSION_SUMMARY] No durable user facts changed for login=%s",
                        login_id,
                    )
                    return False
                result = _updates.apply_profile_update(
                    existing_summary, {"operations": operations}
                )
                if result.accepted:
                    break
                problems = [(e.index, e.code, e.message) for e in result.errors]
                # Only repair syntax/shape failures, not rejected facts or conflicts.
                if any(e.code != _updates.E_INVALID_FORMAT for e in result.errors):
                    logger.warning(
                        "[SESSION_SUMMARY] Invalid LLM operations for login=%s: %s",
                        login_id, problems,
                    )
                    return False

            logger.warning(
                "[SESSION_SUMMARY] Invalid LLM operations for login=%s attempt=%d: %s",
                login_id, attempt + 1, problems,
            )
            if attempt == 1:
                return False
            messages = messages + [
                {"role": "assistant", "content": (raw or "")[:6000]},
                {"role": "user", "content": (
                    "Repair your response using the original User message only. "
                    "Return only {\"operations\": [...]}. Each operation needs "
                    "an op and a non-empty registered path string; use path, not field. "
                    "Do not invent facts or evidence. Validation errors: "
                    + json.dumps(problems, ensure_ascii=False)
                )},
            ]

        if not result.changed:
            logger.info(
                "[SESSION_SUMMARY] No durable user facts changed for login=%s",
                login_id,
            )
            return False

        updated_summary = result.summary
        updated_summary.setdefault("profile", {})["login_id"] = login_id
        logger.info(
            "[SESSION_SUMMARY] Applied %d operation(s) for login=%s; notes=%s",
            len(operations),
            login_id,
            [(i.index, i.code) for i in result.info],
        )

        # try:
        #     self._write_json(
        #         f"user_summary:{login_id}",
        #         updated_summary,
        #         ttl_seconds=int(self.config.summary_session_ttl_s),
        #     )
        #     logger.info(
        #         "[SESSION_SUMMARY] Updated session summary in Redis for login=%s, keys=%s",
        #         login_id,
        #         list(updated_summary.keys()),
        #     )
        # except Exception as exc:
        #     logger.warning(
        #         "[SESSION_SUMMARY] Failed to store session summary in Redis for login=%s: %s",
        #         login_id,
        #         exc,
        #     )
        #     return False

        # try:
        #     facts = summary_to_persona_facts(updated_summary)
        #     if facts:
        #         self._write_json(
        #             f"persona_facts:{login_id}",
        #             facts,
        #             ttl_seconds=24 * 60 * 60,
        #         )
        # except Exception as exc:
        #     logger.debug(
        #         "[SESSION_SUMMARY] Failed to sync persona_facts Redis key for login=%s: %s",
        #         login_id,
        #         exc,
        #     )

        # return True
        if hybrid:
            return await self._commit_hybrid(login_id, operations)

        if raise_on_oracle_failure:
            return await self._write_profile_or_raise(login_id, updated_summary, operations)
        success = await self.oracle_dal.upsert_user_summary(
            login_id=login_id,
            summary_json=updated_summary,
            summary_text=summary_to_text(updated_summary),
        )
        if not success:
            logger.warning(
                "[SESSION_SUMMARY] Oracle write failed for login=%s",
                login_id,
            )
        return success

    async def _read_profile_or_raise(self, login_id: str) -> Optional[Dict[str, Any]]:
        """Read the stored profile; ProfileOracleUnavailable if Oracle is unreachable."""
        if not getattr(self.oracle_dal, "_connected", True):
            raise ProfileOracleUnavailable("Oracle not connected")
        try:
            return await self._get_session_summary(login_id)
        except Exception as exc:
            if _oracle_unreachable(exc):
                raise ProfileOracleUnavailable(f"profile read failed: {exc}") from exc
            raise

    async def _write_profile_or_raise(
        self,
        login_id: str,
        summary: Dict[str, Any],
        operations: List[Dict[str, Any]],
    ) -> bool:
        """Write the profile; ProfileOracleUnavailable (with operations) if unreachable."""
        try:
            success = await self.oracle_dal.upsert_user_summary(
                login_id=login_id,
                summary_json=summary,
                summary_text=summary_to_text(summary),
                strict=True,
            )
        except Exception as exc:
            if _oracle_unreachable(exc):
                raise ProfileOracleUnavailable(
                    f"profile write failed: {exc}", operations=operations
                ) from exc
            logger.error(
                "[SESSION_SUMMARY] Oracle rejected the profile write for login=%s: %s",
                login_id, exc,
            )
            return False
        return bool(success)

    async def apply_operations(
        self, login_id: str, operations: List[Dict[str, Any]]
    ) -> bool:
        """Apply already validated operations to the stored profile (hybrid store off).

        Used to retry a profile write after an Oracle outage
        (oracle_retry_queue.py): the operations are applied to the profile
        stored now, so changes made in the meantime are kept, and no model
        call is needed. Raises ProfileOracleUnavailable while Oracle is
        unreachable. False when nothing changes or the operations no longer
        apply.
        """
        if not operations:
            return False
        existing = await self._read_profile_or_raise(login_id)
        current = _normalize_summary(existing) if existing else _empty_summary()
        current.setdefault("profile", {})["login_id"] = login_id
        result = _updates.apply_profile_update(current, {"operations": operations})
        if not result.accepted:
            logger.warning(
                "[SESSION_SUMMARY] Queued profile changes no longer apply for login=%s: %s",
                login_id, [(e.index, e.code, e.message) for e in result.errors],
            )
            return False
        if not result.changed:
            return False
        summary = result.summary
        summary.setdefault("profile", {})["login_id"] = login_id
        return await self._write_profile_or_raise(login_id, summary, operations)

    async def _commit_hybrid(
        self, login_id: str, operations: List[Dict[str, Any]]
    ) -> bool:
        """Commit validated operations to the hybrid store.

        The operations are applied again to the newest profile inside the
        Redis transaction, so an update that raced this one is kept. Oracle
        is written later by the background writer.
        """
        from app.features.memory.summaries import summary_store as _store

        def mutate(base: Optional[Dict[str, Any]]) -> Any:
            current = _normalize_summary(base) if base else _empty_summary()
            current.setdefault("profile", {})["login_id"] = login_id
            result = _updates.apply_profile_update(current, {"operations": operations})
            if not result.accepted:
                return _store.MutateResult(
                    None,
                    _store.REJECTED,
                    [(e.index, e.code, e.message) for e in result.errors],
                )
            if not result.changed:
                return _store.MutateResult(None, _store.UNCHANGED)
            summary = result.summary
            summary.setdefault("profile", {})["login_id"] = login_id
            # The operations passed evidence checks and registry validation,
            # so a profile they empty is an intentional withdrawal.
            return _store.MutateResult(summary, _store.COMMITTED, allow_empty=True)

        try:
            outcome = await self.hybrid_store.commit(login_id, mutate)
        except _store.ProfileStoreError as exc:
            logger.warning(
                "[SESSION_SUMMARY] Hybrid commit failed for login=%s: %s",
                login_id,
                exc,
            )
            return False
        if outcome.status != _store.COMMITTED:
            logger.info(
                "[SESSION_SUMMARY] Hybrid commit for login=%s: %s %s",
                login_id,
                outcome.status,
                outcome.detail or "",
            )
            return False
        logger.info(
            "[SESSION_SUMMARY] Committed revision %s for login=%s after %d attempt(s)",
            outcome.revision,
            login_id,
            outcome.attempts,
        )
        return True

    async def update_from_profile_facts(
        self,
        login_id: str,
        profile_facts: List[Dict[str, Any]],
        raise_on_oracle_failure: bool = False,
    ) -> bool:
        """Save validated additions when the profile updater could not save a turn.

        Use registered fact aliases only. Never replace existing values or
        bypass the registry's exclusions. Works with direct and hybrid storage.
        raise_on_oracle_failure: as for update_from_turn (hybrid store off).
        """
        if not profile_facts:
            return False
        if self.hybrid_enabled:
            existing = (await self.hybrid_store.load(login_id)).profile
        elif raise_on_oracle_failure:
            existing = await self._read_profile_or_raise(login_id)
        else:
            existing = await self._get_session_summary(login_id)
        current = _normalize_summary(existing) if existing else _empty_summary()
        current.setdefault("profile", {})["login_id"] = login_id
        operations = []
        for fact in profile_facts:
            if not isinstance(fact, dict):
                continue
            key = str(fact.get("key") or "").strip().casefold()
            path = (_registry.resolve_alias(key, _registry.ALIAS_FACT_KEY)
                    or _registry.resolve_alias(key, _registry.ALIAS_FACT_KEY_PREFIX))
            if not path:
                continue
            value = fact.get("value")
            if path.endswith("[].project_name"):
                path = path.split("[]", 1)[0]
                value = {"project_name": value}
            elif path == "team_structure.teammates[].name":
                path = "team_structure.teammates"
                value = {"name": value}
            operation = {"op": "add", "path": path, "value": value}
            result = _updates.apply_profile_update(current, {"operations": [operation]})
            if result.accepted and result.changed:
                operations.append(operation)
                current = result.summary
        if not operations:
            return False
        if self.hybrid_enabled:
            return await self._commit_hybrid(login_id, operations)
        if raise_on_oracle_failure:
            success = await self._write_profile_or_raise(login_id, current, operations)
        else:
            success = await self.oracle_dal.upsert_user_summary(
                login_id=login_id,
                summary_json=current,
                summary_text=summary_to_text(current),
            )
        if success:
            logger.info(
                "[SESSION_SUMMARY] Saved %d extracted fact addition(s) to Oracle for login=%s",
                len(operations), login_id,
            )
        return success

    async def persist(self, login_id: str) -> None:
        """Copy the Redis session summary into the user's current row."""
        try:
            summary_data = self._read_json(f"user_summary:{login_id}")
        except Exception as exc:
            logger.debug(
                "[SESSION_SUMMARY] Redis read failed for persist, login=%s: %s",
                login_id,
                exc,
            )
            return
        if not isinstance(summary_data, dict) or not summary_data:
            logger.debug(
                "[SESSION_SUMMARY] No session summary in Redis for login=%s, skipping persist",
                login_id,
            )
            return

        success = await self.oracle_dal.upsert_user_summary(
            login_id=login_id,
            summary_json=summary_data,
            summary_text=summary_to_text(summary_data),
        )
        if success:
            logger.info(
                "[SESSION_SUMMARY] Persisted session summary to Oracle for login=%s, keys=%s",
                login_id,
                list(summary_data.keys()),
            )
        else:
            logger.warning(
                "[SESSION_SUMMARY] Failed to persist session summary to Oracle for login=%s. "
                "Will retry on next sweep.",
                login_id,
            )

    async def run_persistence_sweep(self) -> None:
        """Persist session summaries for users whose chats have gone idle."""
        idle_cutoff_ms = int(
            (time.time() - self.config.summary_persist_inactivity_s) * 1000
        )
        try:
            candidates = await self.oracle_dal.get_idle_unconsolidated_conversations(
                idle_cutoff_ms=idle_cutoff_ms,
                limit=50,
            )
        except Exception as exc:
            logger.warning(
                "[SUMMARY_SWEEP] Failed to fetch idle conversations: %s", exc
            )
            return
        if not candidates:
            return

        seen_logins = set()
        for candidate in candidates:
            login_id = candidate.get("login_id")
            if not login_id or login_id in seen_logins:
                continue
            seen_logins.add(login_id)
            try:
                await self.persist(login_id)
            except Exception as exc:
                logger.warning(
                    "[SUMMARY_SWEEP] Failed to persist summary for login=%s: %s",
                    login_id,
                    exc,
                )
        if seen_logins:
            logger.info(
                "[SUMMARY_SWEEP] Checked %d unique login(s) for summary persistence",
                len(seen_logins),
            )

    # async def _get_session_summary(self, login_id: str) -> Optional[Dict[str, Any]]:
    #     """Redis session JSON, then the latest Oracle row cached back into Redis."""
    #     try:
    #         cached = self._read_json(f"user_summary:{login_id}")
    #         if isinstance(cached, dict) and cached:
    #             logger.debug(
    #                 "[SESSION_SUMMARY] Retrieved from Redis for login=%s, keys=%s",
    #                 login_id,
    #                 list(cached.keys()),
    #             )
    #             return _normalize_summary(cached)
    #     except Exception as exc:
    #         logger.debug(
    #             "[SESSION_SUMMARY] Redis read failed for login=%s: %s",
    #             login_id,
    #             exc,
    #         )

    #     try:
    #         data = await self.oracle_dal.get_user_summary_json(login_id)
    #     except Exception as exc:
    #         logger.warning(
    #             "[SESSION_SUMMARY] Oracle read failed for login=%s: %s",
    #             login_id,
    #             exc,
    #         )
    #         return None
    #     if not data:
    #         return None
    #     try:
    #         self._write_json(
    #             f"user_summary:{login_id}",
    #             data,
    #             ttl_seconds=int(self.config.summary_session_ttl_s),
    #         )
    #         logger.info(
    #             "[SESSION_SUMMARY] Loaded from Oracle and cached in Redis for login=%s, keys=%s",
    #             login_id,
    #             list(data.keys()),
    #         )
    #     except Exception:
    #         pass
    #     return _normalize_summary(data)
    
    async def _get_session_summary(
        self, login_id: str
    ) -> Optional[Dict[str, Any]]:
        """Read the current user summary directly from Oracle."""
        data = await self.oracle_dal.get_user_summary_json(login_id)
        return _normalize_summary(data) if data else None

    def _read_json(self, key: str) -> Any:
        raw = self._redis().get(key)
        if not raw:
            return None
        return json.loads(raw)

    def _write_json(self, key: str, payload: Any, ttl_seconds: int) -> None:
        self._redis().setex(key, ttl_seconds, json.dumps(payload, ensure_ascii=False))

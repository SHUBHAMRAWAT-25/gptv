"""User profile summary stored in EM_USER_SUMMARY.

This is the previous backend's profile path, kept in one module so it can be
turned off without touching persona-fact storage.

Set SUMMARY_ENABLED=false to stop reading and writing this table. Chat then
uses EM_PERSONA_FACTS again. Removing this module plus the call sites marked
USER SUMMARY in memory_manager.py reverts the integration.

Flow, matching the previous backend:
  1. Before a reply, persona facts come from Redis, then the session summary,
     then the latest EM_USER_SUMMARY row.
  2. After a remembered turn, one model call merges the turn into the session
     JSON in Redis.
  3. After the user has been idle, that JSON is inserted as the next version
     in EM_USER_SUMMARY.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_SUMMARY_MERGE_SYSTEM_PROMPT = (
    "You are a user-profile summarizer. Return exactly one valid JSON object "
    "and nothing else. Do not return Markdown, code fences, explanations, "
    "or comments.\n\n"
    "You receive an existing_summary JSON object and one conversation turn "
    "containing User and Assistant messages. Extract and store only factual "
    "information explicitly provided or confirmed by the USER about their "
    "identity, work, skills, preferences, projects, experience, team, "
    "constraints, or goals. Ignore greetings, questions, temporary details, "
    "and assistant-invented information.\n\n"
    "Use this structure when applicable:\n"
    '{"profile":{},"technical_skills":[],"technical_preferences":{},'
    '"response_preferences":{},"current_projects":[],"previous_projects":[],'
    '"professional_experience":{},"team_structure":{},"constraints":[],'
    '"professional_goals":[]}\n\n'
    "Merge rules:\n"
    "1. Return the COMPLETE updated summary, including unchanged information.\n"
    "2. Never remove existing information unless the user explicitly corrects, "
    "replaces, or withdraws it.\n"
    "3. When the user provides updated information, replace the old value with "
    "the latest user-confirmed value.\n"
    "4. Merge nested objects recursively.\n"
    "5. Append new list values without duplicates.\n"
    "6. If information does not match an existing field, create a descriptive "
    "snake_case key under the most appropriate object. Do not force it into an "
    "incorrect field.\n"
    "7. If the user starts a new project, move the completed project to "
    "previous_projects and store the new project in current_projects.\n"
    "8. Preserve JSON types: objects remain objects, arrays remain arrays, "
    "numbers remain numbers, booleans remain booleans, and strings remain "
    "strings.\n"
    "9. profile.login_id is supplied by the application. Preserve it exactly "
    "and never invent or change it.\n"
    "10. If the user provides no useful personal fact, return existing_summary "
    "unchanged.\n\n"
    "Keep the summary concise but complete."
)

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


class UserSummaryService:
    """Redis session summary plus EM_USER_SUMMARY persistence."""

    def __init__(self, config: Any, oracle_dal: Any) -> None:
        self.config = config
        self.oracle_dal = oracle_dal

    def _redis(self) -> Any:
        from apex_backend.infrastructure import redis_store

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
    ) -> bool:
        """Merge this turn into the Redis session summary.

        Runs after the user already has the reply. A failed model call leaves
        the stored summary unchanged.
        """
        if not human_message or not human_message.strip():
            return False

        existing_summary = await self._get_session_summary(login_id)
        if existing_summary is None:
            existing_summary = _empty_summary()
        else:
            existing_summary = _normalize_summary(existing_summary)
        existing_summary.setdefault("profile", {})["login_id"] = login_id

        max_chars = int(self.config.memory_extraction_max_chars)
        user_content = (
            f"existing_summary: {json.dumps(existing_summary, ensure_ascii=False)}\n\n"
            f"User: {(human_message or '')[:max_chars]}\n"
            f"Assistant: {(ai_message or '')[:max_chars]}"
        )
        messages = [
            {"role": "system", "content": _SUMMARY_MERGE_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        try:
            from apex_backend.libs.llm import chat as llm_chat

            raw = await asyncio.to_thread(
                llm_chat,
                messages,
                0.0,
                2048,
                call_site="summary_merge",
            )
        except Exception as exc:
            logger.warning(
                "[SESSION_SUMMARY] LLM merge call failed for login=%s: %s",
                login_id,
                exc,
            )
            return False

        updated_summary = parse_summary_json(raw or "")
        if updated_summary is None:
            logger.warning(
                "[SESSION_SUMMARY] Failed to parse LLM summary response for login=%s. "
                "Raw preview: %s",
                login_id,
                (raw or "")[:300],
            )
            return False

        updated_summary = _normalize_summary(updated_summary)
        updated_summary.setdefault("profile", {})["login_id"] = login_id
        if updated_summary == existing_summary:
            logger.info(
                "[SESSION_SUMMARY] No durable user facts changed for login=%s",
                login_id,
            )
            return False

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

    async def update_from_profile_facts(
        self,
        login_id: str,
        profile_facts: List[Dict[str, Any]],
    ) -> bool:
        """Merge extracted persona facts into the durable typed summary.

        The extraction worker writes EM_PERSONA_FACTS independently from the
        optional LLM summary merge.  This bridge keeps EM_USER_SUMMARY in sync
        with those facts without depending on a second model response.
        """
        if not profile_facts:
            return False

        existing_summary = await self._get_session_summary(login_id)
        if existing_summary is None:
            existing_summary = _empty_summary()
        existing_summary = _normalize_summary(existing_summary)
        existing_summary.setdefault("profile", {})["login_id"] = login_id

        updated_summary, changed = _merge_profile_facts_into_summary(
            existing_summary,
            profile_facts,
        )
        updated_summary.setdefault("profile", {})["login_id"] = login_id
        if not changed:
            logger.info(
                "[SESSION_SUMMARY] Extracted facts already present for login=%s",
                login_id,
            )
            return False

        try:
            self._write_json(
                f"user_summary:{login_id}",
                updated_summary,
                ttl_seconds=int(self.config.summary_session_ttl_s),
            )
            facts = summary_to_persona_facts(updated_summary)
            if facts:
                self._write_json(
                    f"persona_facts:{login_id}",
                    facts,
                    ttl_seconds=24 * 60 * 60,
                )
            logger.info(
                "[SESSION_SUMMARY] Merged extracted facts into summary for login=%s",
                login_id,
            )
        except Exception as exc:
            logger.warning(
                "[SESSION_SUMMARY] Failed to cache fact-merged summary for login=%s: %s",
                login_id,
                exc,
            )
            return False

        return True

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

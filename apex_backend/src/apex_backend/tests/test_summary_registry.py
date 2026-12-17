"""Consistency tests for apex_backend.episodic_memory.summary_registry.

The registry is not wired into the pipeline yet. These tests check that it
stays internally consistent and that it agrees with the code that already
reads and writes EM_USER_SUMMARY (user_summary.py, oracle_dal.py and the
extraction prompts in memory_manager.py). They only read that code.
"""

import ast
import inspect
import json
import re
import textwrap
from copy import deepcopy

import pytest

from apex_backend.episodic_memory import user_summary
from apex_backend.episodic_memory.repository import dal as oracle_dal
from apex_backend.episodic_memory.service import manager as memory_manager
from apex_backend.episodic_memory import summary_registry as reg

PATH_RE = re.compile(r"^[a-z][a-z0-9_]*(\[\])?(\.[a-z][a-z0-9_]*(\[\])?)*$")


def _function_literal(func, name):
    """Literal value assigned to local variable ``name`` inside ``func``."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in {func.__name__}")


def _section_of_fact_key(key):
    matches = [s for s in reg.SECTION_ORDER if key == s or key.startswith(s + "_")]
    assert matches, key
    return max(matches, key=len)


# ---------------------------------------------------------------------------
# Sections match the existing schema
# ---------------------------------------------------------------------------

def test_core_sections_match_default_summary_names_order_and_types():
    default = user_summary._DEFAULT_SUMMARY
    assert reg.CORE_SECTION_ORDER == tuple(default)
    for name, value in default.items():
        expected = reg.OBJECT if isinstance(value, dict) else reg.ARRAY
        assert reg.SECTIONS[name].container == expected, name
        assert reg.FIELDS[name].types == (expected,), name


def test_sections_match_merge_prompt_structure():
    prompt = user_summary._SUMMARY_MERGE_SYSTEM_PROMPT
    start = prompt.index('{"profile"')
    end = prompt.index("]}", start) + 2
    structure = json.loads(prompt[start:end])
    assert tuple(structure)[:len(reg.CORE_SECTION_ORDER)] == reg.CORE_SECTION_ORDER
    assert tuple(structure) == reg.SECTION_ORDER
    for name, value in structure.items():
        expected = reg.OBJECT if isinstance(value, dict) else reg.ARRAY
        assert reg.SECTIONS[name].container == expected


def test_only_new_top_level_key_is_the_fallback_section():
    extra = [s for s in reg.SECTION_ORDER if s not in user_summary._DEFAULT_SUMMARY]
    assert extra == [reg.FALLBACK_SECTION]
    assert reg.SECTION_ORDER[-1] == reg.FALLBACK_SECTION
    assert not reg.SECTIONS[reg.FALLBACK_SECTION].core


def test_persona_categories_match_flattener_and_store():
    allowed = oracle_dal.OracleDAL.STANDARDIZED_CATEGORIES
    for spec in reg.iter_fields():
        category = reg.persona_category_for(spec.path)
        assert category in allowed
        # The flattener sees list items as "<path>_<index>", not "[]".
        flattened = spec.path.replace("[]", "_0")
        assert user_summary._fact_category(flattened) == category, spec.path


# ---------------------------------------------------------------------------
# Every field the current code reads or writes is registered
# ---------------------------------------------------------------------------

def test_summary_key_map_paths_are_registered_with_same_category():
    for path, (_, category) in user_summary._SUMMARY_KEY_MAP.items():
        assert path in reg.FIELDS, path
        assert reg.persona_category_for(path) == category


def test_legacy_summary_keys_are_registered_aliases():
    for legacy, (parent, child) in user_summary._LEGACY_SUMMARY_KEYS.items():
        expected = parent if child is None else f"{parent}.{child}"
        assert expected in reg.FIELDS
        assert reg.resolve_alias(legacy, reg.ALIAS_LEGACY_TOP_LEVEL) == expected


def test_summary_to_text_fields_are_registered():
    for path in ("profile.name", "profile.designation", "profile.company",
                 "profile.department", "profile.location",
                 "technical_skills", "technical_preferences",
                 "current_projects[].project_name", "professional_goals"):
        assert path in reg.FIELDS, path
    experience_keys = _function_literal(user_summary.summary_to_text, "experience_keys")
    for key in experience_keys:
        path = f"professional_experience.{key}"
        assert reg.resolve_path(path) is not None, path


def test_fact_bridge_profile_fields_agree_with_fact_key_aliases():
    profile_fields = _function_literal(
        user_summary._merge_profile_facts_into_summary, "profile_fields"
    )
    for fact_key, profile_key in profile_fields.items():
        assert (reg.resolve_alias(fact_key, reg.ALIAS_FACT_KEY)
                == f"profile.{profile_key}"), fact_key


@pytest.mark.parametrize("fact_key, value, path", [
    ("manager", "M", "team_structure.manager"),
    ("manager_name", "M", "team_structure.manager"),
    ("reporting_manager", "M", "team_structure.manager"),
    ("boss", "M", "team_structure.manager"),
    ("manager_role", "Director", "team_structure.manager_role"),
    ("manager_designation", "Director", "team_structure.manager_role"),
    ("team", "Squad", "team_structure.team"),
    ("team_name", "Squad", "team_structure.team"),
    ("department_team", "Squad", "team_structure.team"),
])
def test_fact_bridge_writes_alias_targets(fact_key, value, path):
    summary, changed = user_summary._merge_profile_facts_into_summary(
        user_summary._empty_summary(), [{"key": fact_key, "value": value}]
    )
    assert changed
    assert reg.resolve_alias(fact_key, reg.ALIAS_FACT_KEY) == path
    section, key = path.split(".")
    assert summary[section][key] == value


@pytest.mark.parametrize("fact_key, path", [
    ("project_apex", "current_projects[].project_name"),
    ("skill_python", "technical_skills"),
    ("technology_kafka", "technical_skills"),
    ("tech_redis", "technical_skills"),
    ("goal_promotion", "professional_goals"),
    ("constraint_onprem", "constraints"),
])
def test_fact_bridge_prefixes_agree_with_prefix_aliases(fact_key, path):
    summary, changed = user_summary._merge_profile_facts_into_summary(
        user_summary._empty_summary(), [{"key": fact_key, "value": "V"}]
    )
    assert changed
    assert reg.resolve_alias(fact_key) == path
    if path.endswith("[].project_name"):
        assert summary["current_projects"] == [{"project_name": "V"}]
    else:
        assert summary[path] == ["V"]


def _prompt_keys(prompt, start_marker):
    start = prompt.index(start_marker) + len(start_marker)
    end = prompt.index(".", start)
    return [k.strip() for k in prompt[start:end].split(",")]


@pytest.mark.parametrize("keys", [
    _prompt_keys(memory_manager._EXTRACTION_SYSTEM_PROMPT, "Preferred keys: "),
    _prompt_keys(memory_manager._CONSOLIDATION_SYSTEM_PROMPT, "Use atomic keys: "),
    sorted(oracle_dal.OracleDAL.PREFERRED_FACT_KEYS),
], ids=["extraction_prompt", "consolidation_prompt", "preferred_fact_keys"])
def test_every_existing_fact_key_is_mapped_or_excluded(keys):
    assert keys
    for key in keys:
        concrete = re.sub(r"<[^>]+>", "x", key)
        mapped = reg.resolve_alias(concrete)
        excluded = reg.is_excluded_key(concrete)
        assert mapped or excluded, key
        assert not (mapped and excluded), key


# ---------------------------------------------------------------------------
# Registry is internally consistent
# ---------------------------------------------------------------------------

def test_paths_are_well_formed_and_parents_exist():
    for spec in reg.iter_fields():
        assert PATH_RE.match(spec.path), spec.path
        assert not spec.path.endswith("[]"), spec.path
        assert spec.section in reg.SECTIONS, spec.path
        if spec.parent is not None:
            parent = reg.FIELDS.get(spec.parent)
            assert parent is not None, spec.path
            if spec.path.startswith(spec.parent + "[]."):
                assert parent.item_types == (reg.OBJECT,), spec.path
            else:
                assert parent.types == (reg.OBJECT,), spec.path
    assert set(reg.SECTIONS) <= set(reg.FIELDS)


def test_field_metadata_is_complete():
    for spec in reg.iter_fields():
        assert spec.description.strip(), spec.path
        assert spec.examples, spec.path
        assert spec.types and set(spec.types) <= reg.JSON_TYPES, spec.path
        assert spec.status in (reg.EXISTING, reg.NEW, reg.LEGACY), spec.path
        if reg.ARRAY in spec.types:
            assert spec.item_types, spec.path
        else:
            assert not spec.item_types and not spec.legacy_item_types, spec.path
        if spec.status == reg.LEGACY:
            assert spec.prefer in reg.FIELDS, spec.path
        else:
            assert spec.prefer is None, spec.path
        json.dumps(reg.field_contract(spec.path))


def test_examples_have_accepted_types_and_only_registered_keys():
    for spec in reg.iter_fields():
        children = {reg.FIELDS[c].name for c in reg.CHILDREN.get(spec.path, ())}
        for example in spec.examples:
            assert reg.value_matches(spec, example, allow_legacy=False), spec.path
            if isinstance(example, dict):
                assert set(example) <= children, spec.path
            if isinstance(example, list) and spec.item_types == (reg.OBJECT,):
                for item in example:
                    assert set(item) <= children, spec.path


def test_value_matches_types():
    years = reg.FIELDS["professional_experience.years_of_experience"]
    assert reg.value_matches(years, 8)
    assert reg.value_matches(years, "5+")
    assert not reg.value_matches(years, True)
    assert not reg.value_matches(years, [8])
    projects = reg.FIELDS["current_projects"]
    assert reg.value_matches(projects, ["Apex", {"project_name": "Recon"}])
    assert not reg.value_matches(projects, ["Apex"], allow_legacy=False)
    skills = reg.FIELDS["technical_skills"]
    assert not reg.value_matches(skills, [{"name": "Python"}])


def test_object_arrays_have_identity_fields():
    for spec in reg.iter_fields():
        if spec.item_types == (reg.OBJECT,):
            identities = [c for c in reg.CHILDREN[spec.path] if reg.FIELDS[c].identity]
            assert identities, spec.path
    for spec in reg.iter_fields():
        if spec.identity:
            assert spec.is_item_field, spec.path


def test_mirrors_point_to_equal_fields():
    mirrors = [s for s in reg.iter_fields() if s.mirror_of]
    assert {m.path for m in mirrors} == {
        "professional_experience.manager", "professional_experience.manager_role",
    }
    for mirror in mirrors:
        target = reg.FIELDS[mirror.mirror_of]
        assert target.mirror_of is None
        assert target.types == mirror.types
        assert target.examples[0] == mirror.examples[0]


def test_only_login_id_is_application_owned():
    owned = [s.path for s in reg.iter_fields() if not s.model_writable]
    assert owned == ["profile.login_id"]


def test_reserved_manager_keys_only_at_allowed_paths():
    for spec in reg.iter_fields():
        if spec.section in reg.RESERVED_KEY_SCOPE and spec.name in reg.RESERVED_MANAGER_KEYS:
            assert spec.path in reg.RESERVED_KEY_PATHS, spec.path
    assert reg.RESERVED_KEY_PATHS <= set(reg.FIELDS)


def test_aliases_are_unique_and_target_registered_fields():
    seen = set()
    for alias in reg.ALIASES:
        assert alias.kind in reg.ALIAS_KINDS
        assert (alias.kind, alias.alias) not in seen, alias
        seen.add((alias.kind, alias.alias))
        assert alias.target in reg.FIELDS, alias
        assert not reg.is_excluded_key(alias.alias), alias
        if alias.kind == reg.ALIAS_STORED_PATH:
            assert PATH_RE.match(alias.alias), alias
            assert alias.alias not in reg.FIELDS, alias
            assert reg.resolve_path(alias.alias) == alias.target
        if alias.kind in (reg.ALIAS_FACT_KEY, reg.ALIAS_FACT_KEY_PREFIX):
            assert alias.alias == reg.normalize_key(alias.alias) + (
                "_" if alias.kind == reg.ALIAS_FACT_KEY_PREFIX else ""
            ), alias


def test_resolve_alias_prefers_exact_fact_keys_over_prefixes():
    assert reg.resolve_alias("project_name") == "current_projects[].project_name"
    assert reg.resolve_alias("teammate_priya") == "team_structure.teammates[].name"
    assert reg.resolve_alias("teammate_") is None  # prefix needs a suffix
    assert reg.resolve_alias("Full Name") == "profile.name"
    assert reg.resolve_alias("unknown_key") is None


def test_overlap_rules_reference_registered_paths():
    ids = [rule.id for rule in reg.OVERLAP_RULES]
    assert len(ids) == len(set(ids))
    for rule in reg.OVERLAP_RULES:
        assert len(rule.paths) >= 2, rule.id
        assert rule.guidance.strip(), rule.id
        for path in rule.paths:
            assert reg.resolve_path(path) is not None, (rule.id, path)
        if rule.preferred is not None:
            assert rule.preferred in reg.FIELDS and rule.preferred in rule.paths


def test_every_section_has_a_fallback():
    for name, section in reg.SECTIONS.items():
        object_like = section.container == reg.OBJECT or name in reg.PROJECT_SECTIONS
        if object_like:
            notes = reg.FIELDS[section.notes_path]
            assert notes.name == reg.NOTES_KEY
            assert notes.item_types == (reg.STRING,)
            assert reg.fallback_path(name) == section.notes_path
        else:
            assert section.notes_path is None
            assert reg.fallback_path(name) == reg.FALLBACK_SECTION
    assert reg.fallback_path(None) == reg.FALLBACK_SECTION
    assert reg.fallback_path("not_a_section") == reg.FALLBACK_SECTION
    assert reg.FIELDS[reg.FALLBACK_SECTION].item_types == (reg.STRING,)
    assert [step for step, _ in reg.FALLBACK_STEPS] == [
        "authoritative_field", "alias", "section_notes",
        "additional_information", "exclude",
    ]


# ---------------------------------------------------------------------------
# Exclusions
# ---------------------------------------------------------------------------

def test_no_registered_field_holds_excluded_information():
    for spec in reg.iter_fields():
        for token in spec.path.split("."):
            assert not reg.is_excluded_key(token.removesuffix("[]")), spec.path


def test_exclusion_rule_examples_are_detected():
    for rule in reg.EXCLUSION_RULES:
        for key in rule.examples:
            assert reg.excluded_rule_for(key) == rule.id, key


@pytest.mark.parametrize("key", [
    "manager_email", "teammate_priya_phone", "client_contact", "hr_contact",
    "Home Address", "email", "date_of_birth", "linkedin_url",
])
def test_contact_and_personal_keys_are_excluded(key):
    assert reg.is_excluded_key(key)


@pytest.mark.parametrize("key", [
    "name", "manager", "company", "location", "timezone", "languages",
    "ip_address", "mobile_framework", "font_family", "token_budget",
    "page_count", "pipeline",
])
def test_professional_keys_are_not_excluded(key):
    assert not reg.is_excluded_key(key)


# ---------------------------------------------------------------------------
# Compatibility with existing code and stored data
# ---------------------------------------------------------------------------

def test_example_summary_passes_through_existing_normalisation_unchanged():
    example = reg.build_example_summary()
    assert tuple(example) == reg.SECTION_ORDER
    assert user_summary._normalize_summary(deepcopy(example)) == example
    merged, changed = user_summary._merge_profile_facts_into_summary(deepcopy(example), [])
    assert merged == example and not changed
    assert user_summary.parse_summary_json(json.dumps(example)) == example


def test_example_summary_flattens_with_registry_categories():
    example = reg.build_example_summary()
    facts = oracle_dal._persona_facts_from_summary_row(example)
    assert facts
    for fact in facts:
        section = _section_of_fact_key(fact["key"])
        assert fact["category"] == reg.SECTIONS[section].persona_category, fact
        assert not reg.is_excluded_key(fact["key"]), fact
    session_facts = user_summary.summary_to_persona_facts(example)
    assert len(session_facts) == len(facts)


def test_example_summary_text_uses_registered_fields():
    example = reg.build_example_summary()
    text = user_summary.summary_to_text(example)
    for value in ("Sandip Kulkarni", "Senior Data Engineer", "BGN Technologies",
                  "Apex Memory Service", "Python", "Move into an ML architect role",
                  "Infosys", "Hemang Gor"):
        assert value in text, value


@pytest.mark.parametrize("fact_key, value, fields", [
    ("manager_name", "New Boss",
     ("team_structure.manager", "professional_experience.manager")),
    ("manager_role", "Director",
     ("team_structure.manager_role", "professional_experience.manager_role")),
])
def test_manager_correction_changes_only_reserved_paths(fact_key, value, fields):
    example = reg.build_example_summary()
    expected = deepcopy(example)
    for path in fields:
        section, key = path.split(".")
        expected[section][key] = value
    merged, changed = user_summary._merge_profile_facts_into_summary(
        deepcopy(example), [{"key": fact_key, "value": value, "category": "work_contacts"}]
    )
    assert changed
    assert merged == expected


LEGACY_STORED_SUMMARY = {
    "Name": "Sandip",
    "profile": {
        "login_id": "sandip.k",
        "full_name": "Sandip K",
        "role": "Data Engineer",
        "email": "sandip@corp.example",
        "favourite_editor": "vim",
    },
    "technical_skills": ["Python", "SQL"],
    "current_projects": ["Apex", {"project_name": "Recon", "name": "Recon v2", "role": "lead"}],
    "professional_experience": {
        "manager_name": "Hemang",
        "experience_years": "5+",
        "custom": {"note": "kept"},
    },
    "team_structure": {"manager": "Hemang", "manager_email": "h@corp.example"},
    "constraints": [],
    "legacy_root": "kept",
}


def test_audit_classifies_legacy_summary_without_changing_it():
    stored = deepcopy(LEGACY_STORED_SUMMARY)
    audit = {a.path: a for a in reg.audit_summary(stored)}
    assert stored == LEGACY_STORED_SUMMARY

    expected = {
        "Name": (reg.AUDIT_ALIAS, "profile.name"),
        "profile.login_id": (reg.AUDIT_AUTHORITATIVE, "profile.login_id"),
        "profile.full_name": (reg.AUDIT_ALIAS, "profile.name"),
        "profile.role": (reg.AUDIT_ALIAS, "profile.designation"),
        "profile.email": (reg.AUDIT_EXCLUDED, None),
        "profile.favourite_editor": (reg.AUDIT_UNREGISTERED, None),
        "technical_skills": (reg.AUDIT_AUTHORITATIVE, "technical_skills"),
        "current_projects[0]": (reg.AUDIT_ALIAS, "current_projects[].project_name"),
        "current_projects[1].project_name":
            (reg.AUDIT_AUTHORITATIVE, "current_projects[].project_name"),
        "current_projects[1].name": (reg.AUDIT_ALIAS, "current_projects[].project_name"),
        "current_projects[1].role": (reg.AUDIT_ALIAS, "current_projects[].user_role"),
        "professional_experience.manager_name": (reg.AUDIT_ALIAS, "team_structure.manager"),
        "professional_experience.experience_years":
            (reg.AUDIT_ALIAS, "professional_experience.years_of_experience"),
        "professional_experience.custom.note": (reg.AUDIT_UNREGISTERED, None),
        "team_structure.manager": (reg.AUDIT_AUTHORITATIVE, "team_structure.manager"),
        "team_structure.manager_email": (reg.AUDIT_EXCLUDED, None),
        "legacy_root": (reg.AUDIT_UNREGISTERED, None),
    }
    assert {path: (a.status, a.target) for path, a in audit.items()} == expected
    assert audit["profile.email"].rule == "contact_details"
    assert audit["team_structure.manager_email"].rule == "contact_details"
    assert reg.PRESERVE_EXISTING_VALUES is True


def test_existing_normalisation_keeps_every_legacy_value():
    normalized = user_summary._normalize_summary(deepcopy(LEGACY_STORED_SUMMARY))
    assert normalized["profile"]["name"] == "Sandip"
    for key, value in LEGACY_STORED_SUMMARY["profile"].items():
        assert normalized["profile"][key] == value
    for section in ("technical_skills", "professional_experience", "team_structure",
                    "legacy_root"):
        assert normalized[section] == LEGACY_STORED_SUMMARY[section]
    assert normalized["current_projects"] == LEGACY_STORED_SUMMARY["current_projects"]


def test_example_summary_audits_as_fully_authoritative():
    audit = reg.audit_summary(reg.build_example_summary())
    assert audit
    assert {a.status for a in audit} == {reg.AUDIT_AUTHORITATIVE}
    leaf_paths = {a.registry_path for a in audit}
    expected_leaves = {p for p in reg.FIELDS if p not in reg.CHILDREN}
    assert leaf_paths == expected_leaves

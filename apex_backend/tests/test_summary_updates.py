"""Unit tests for app.features.memory.summaries.summary_updates.

Pure in-memory tests: no LLM, Redis or Oracle.
"""

import ast
import inspect
from copy import deepcopy

import pytest

from app.features.memory.summaries import summary_registry as reg
from app.features.memory.summaries import summary_updates as su
from app.features.memory.summaries import user_summary


def base():
    return {
        "profile": {
            "login_id": "sandip.k",
            "name": "Sandip",
            "designation": "Data Engineer",
            "favourite_editor": "vim",
        },
        "technical_skills": ["Python", "SQL"],
        "technical_preferences": {},
        "response_preferences": {"general": "Short answers"},
        "current_projects": [{
            "project_name": "Apex",
            "status": "active",
            "technologies": ["Redis"],
            "legacy_flag": True,
        }],
        "previous_projects": [],
        "professional_experience": {
            "manager": "Hemang",
            "manager_name": "Hemang",
            "ai_experience_years": 3,
        },
        "team_structure": {"team": "Platform", "manager": "Hemang"},
        "constraints": [],
        "professional_goals": [],
        "legacy_root": "kept",
    }


def run(summary, *ops):
    return su.apply_profile_update(summary, {"operations": list(ops)})


def ok(summary, *ops):
    result = run(summary, *ops)
    assert result.accepted, result.errors
    return result


def codes(issues):
    return [issue.code for issue in issues]


def error_code(summary, op):
    result = run(summary, op)
    assert not result.accepted
    assert result.summary == summary
    assert len(result.errors) == 1, result.errors
    return result.errors[0].code


# ---------------------------------------------------------------------------
# Text and number fields in object sections
# ---------------------------------------------------------------------------

def test_set_corrects_a_text_field_and_keeps_everything_else():
    original = base()
    result = ok(original, {"op": "set", "path": "profile.designation", "value": " Lead Engineer "})
    expected = base()
    expected["profile"]["designation"] = "Lead Engineer"
    assert result.summary == expected
    assert result.changed
    assert original == base()  # input not mutated


def test_add_fills_an_empty_field_but_never_overwrites():
    result = ok(base(), {"op": "add", "path": "profile.company", "value": "BGN"})
    assert result.summary["profile"]["company"] == "BGN"

    same = ok(base(), {"op": "add", "path": "profile.designation", "value": "data engineer"})
    assert not same.changed and codes(same.info) == [su.I_UNCHANGED]

    assert error_code(base(), {"op": "add", "path": "profile.designation",
                               "value": "Architect"}) == su.E_CONFLICT


def test_add_creates_missing_section_objects():
    summary = {"profile": {"login_id": "sandip.k"}}
    result = ok(summary,
                {"op": "add", "path": "response_preferences.tone", "value": "formal"},
                {"op": "set", "path": "professional_experience.years_of_experience", "value": "5+"})
    assert result.summary["response_preferences"] == {"tone": "formal"}
    assert result.summary["professional_experience"] == {"years_of_experience": "5+"}


def test_withdrawals_of_text_fields():
    result = ok(base(), {"op": "remove", "path": "profile.designation"})
    assert "designation" not in result.summary["profile"]

    guarded = ok(base(), {"op": "remove", "path": "profile.designation",
                          "value": "DATA ENGINEER"})
    assert "designation" not in guarded.summary["profile"]

    assert error_code(base(), {"op": "remove", "path": "profile.designation",
                               "value": "Architect"}) == su.E_CONFLICT

    absent = ok(base(), {"op": "remove", "path": "profile.timezone"})
    assert not absent.changed and codes(absent.info) == [su.I_NOT_PRESENT]


def test_legacy_alias_path_is_resolved_to_registered_path():
    result = ok(base(), {"op": "set", "path": "profile.full_name", "value": "Sandip K"})
    assert result.summary["profile"]["name"] == "Sandip K"
    assert "full_name" not in result.summary["profile"]
    assert su.I_ALIAS_RESOLVED in codes(result.info)


# ---------------------------------------------------------------------------
# Manager: mirror copies and legacy aliases stay consistent
# ---------------------------------------------------------------------------

def test_manager_correction_updates_mirror_and_existing_legacy_keys():
    result = ok(base(), {"op": "set", "path": "team_structure.manager", "value": "Anita"})
    assert result.summary["team_structure"]["manager"] == "Anita"
    assert result.summary["professional_experience"]["manager"] == "Anita"
    assert result.summary["professional_experience"]["manager_name"] == "Anita"
    assert "manager_name" not in result.summary["team_structure"]  # not invented
    assert su.I_SYNCED in codes(result.info)


def test_manager_withdrawal_removes_mirror_and_legacy_keys():
    result = ok(base(), {"op": "remove", "path": "team_structure.manager"})
    assert "manager" not in result.summary["team_structure"]
    assert "manager" not in result.summary["professional_experience"]
    assert "manager_name" not in result.summary["professional_experience"]
    assert result.summary["professional_experience"]["ai_experience_years"] == 3


def test_manager_addition_respects_a_value_held_only_in_copies():
    summary = base()
    del summary["team_structure"]["manager"]
    assert error_code(summary, {"op": "add", "path": "team_structure.manager",
                                "value": "Bob"}) == su.E_CONFLICT

    empty = {"team_structure": {}}
    result = ok(empty, {"op": "add", "path": "team_structure.manager_role", "value": "Director"})
    assert result.summary["team_structure"]["manager_role"] == "Director"
    assert result.summary["professional_experience"]["manager_role"] == "Director"


# ---------------------------------------------------------------------------
# Text lists: top-level sections and nested fields
# ---------------------------------------------------------------------------

def test_add_to_top_level_list_skips_duplicates_case_insensitively():
    result = ok(base(), {"op": "add", "path": "technical_skills",
                         "value": ["python", "FastAPI", "fastapi", " Kafka "]})
    assert result.summary["technical_skills"] == ["Python", "SQL", "FastAPI", "Kafka"]
    assert su.I_DUPLICATE_IGNORED in codes(result.info)


def test_constraints_and_goals_accept_single_values():
    result = ok(base(),
                {"op": "add", "path": "constraints", "value": "Must deploy on-prem only"},
                {"op": "add", "path": "professional_goals", "value": "Become an ML architect"})
    assert result.summary["constraints"] == ["Must deploy on-prem only"]
    assert result.summary["professional_goals"] == ["Become an ML architect"]


def test_list_replacement_and_withdrawals():
    replaced = ok(base(), {"op": "set", "path": "technical_skills", "value": ["Go", "go", "Rust"]})
    assert replaced.summary["technical_skills"] == ["Go", "Rust"]

    one = ok(base(), {"op": "remove", "path": "technical_skills", "value": ["sql", "Perl"]})
    assert one.summary["technical_skills"] == ["Python"]
    assert su.I_NOT_PRESENT in codes(one.info)

    cleared = ok(base(), {"op": "remove", "path": "technical_skills"})
    assert cleared.summary["technical_skills"] == []  # core section keeps its type


def test_nested_text_lists_in_object_sections():
    result = ok(base(),
                {"op": "add", "path": "profile.languages", "value": ["English", "Marathi"]},
                {"op": "add", "path": "technical_preferences.preferred_tools", "value": "VS Code"},
                {"op": "add", "path": "response_preferences.format", "value": "bullet points"})
    assert result.summary["profile"]["languages"] == ["English", "Marathi"]
    assert result.summary["technical_preferences"]["preferred_tools"] == ["VS Code"]
    assert result.summary["response_preferences"]["format"] == ["bullet points"]
    assert result.summary["response_preferences"]["general"] == "Short answers"

    withdrawn = ok(result.summary, {"op": "remove", "path": "profile.languages"})
    assert "languages" not in withdrawn.summary["profile"]


# ---------------------------------------------------------------------------
# Fallback fields
# ---------------------------------------------------------------------------

def test_fallback_notes_and_additional_information():
    result = ok(base(),
                {"op": "add", "path": "profile.notes", "value": "Joined BGN in 2021"},
                {"op": "add", "path": "team_structure.notes",
                 "value": "Team is split across Pune and London"},
                {"op": "add", "path": "current_projects[].notes",
                 "match": {"project_name": "Apex"}, "value": "Uses a shared staging cluster"},
                {"op": "add", "path": "additional_information",
                 "value": ["Company is migrating to SAP in 2027",
                           "company is migrating to SAP in 2027"]})
    summary = result.summary
    assert summary["profile"]["notes"] == ["Joined BGN in 2021"]
    assert summary["team_structure"]["notes"] == ["Team is split across Pune and London"]
    assert summary["current_projects"][0]["notes"] == ["Uses a shared staging cluster"]
    assert summary["additional_information"] == ["Company is migrating to SAP in 2027"]

    withdrawn = ok(summary, {"op": "remove", "path": "additional_information",
                             "value": "COMPANY IS MIGRATING TO SAP IN 2027"})
    assert withdrawn.summary["additional_information"] == []


# ---------------------------------------------------------------------------
# Object arrays: projects
# ---------------------------------------------------------------------------

def test_add_project_merges_by_identity_without_losing_fields():
    result = ok(base(), {"op": "add", "path": "current_projects", "value": {
        "project_name": "apex", "user_role": "Tech lead", "technologies": ["redis", "Kafka"],
    }})
    projects = result.summary["current_projects"]
    assert projects == [{
        "project_name": "Apex",
        "status": "active",
        "technologies": ["Redis", "Kafka"],
        "legacy_flag": True,
        "user_role": "Tech lead",
    }]
    assert su.I_DUPLICATE_IGNORED in codes(result.info)


def test_add_new_projects_appends_and_conflicts_need_set():
    result = ok(base(), {"op": "add", "path": "current_projects", "value": [
        {"project_name": "Recon", "status": "planned"},
    ]})
    assert [p["project_name"] for p in result.summary["current_projects"]] == ["Apex", "Recon"]

    assert error_code(base(), {"op": "add", "path": "current_projects", "value": {
        "project_name": "Apex", "status": "on_hold"}}) == su.E_CONFLICT


def test_partial_project_updates_with_match():
    patched = ok(base(), {"op": "set", "path": "current_projects",
                          "match": {"project_name": "APEX"},
                          "value": {"status": "on_hold", "client": "Retail Banking"}})
    project = patched.summary["current_projects"][0]
    assert project["status"] == "on_hold" and project["client"] == "Retail Banking"
    assert project["legacy_flag"] is True and project["technologies"] == ["Redis"]

    field = ok(base(), {"op": "set", "path": "current_projects[].status",
                        "match": {"project_name": "Apex"}, "value": "planned"})
    assert field.summary["current_projects"][0]["status"] == "planned"

    removed_field = ok(base(), {"op": "remove", "path": "current_projects[].technologies",
                                "match": {"project_name": "Apex"}})
    assert "technologies" not in removed_field.summary["current_projects"][0]


def test_rename_project_and_reject_duplicate_identity():
    summary = ok(base(), {"op": "add", "path": "current_projects",
                          "value": {"project_name": "Recon"}}).summary
    renamed = ok(summary, {"op": "set", "path": "current_projects[].project_name",
                           "match": {"project_name": "Apex"}, "value": "Apex v2"})
    assert renamed.summary["current_projects"][0]["project_name"] == "Apex v2"

    assert error_code(summary, {"op": "set", "path": "current_projects[].project_name",
                                "match": {"project_name": "Apex"},
                                "value": "recon"}) == su.E_DUPLICATE_IDENTITY


def test_withdraw_and_move_projects():
    removed = ok(base(), {"op": "remove", "path": "current_projects",
                          "match": {"project_name": "apex"}})
    assert removed.summary["current_projects"] == []

    moved = ok(base(),
               {"op": "move", "path": "current_projects",
                "match": {"project_name": "Apex"}, "to": "previous_projects"},
               {"op": "set", "path": "previous_projects[].status",
                "match": {"project_name": "Apex"}, "value": "completed"})
    assert moved.summary["current_projects"] == []
    assert moved.summary["previous_projects"] == [{
        "project_name": "Apex", "status": "completed",
        "technologies": ["Redis"], "legacy_flag": True,
    }]

    summary = deepcopy(base())
    summary["previous_projects"] = [{"project_name": "Apex"}]
    assert error_code(summary, {"op": "move", "path": "current_projects",
                                "match": {"project_name": "Apex"},
                                "to": "previous_projects"}) == su.E_DUPLICATE_IDENTITY


def test_legacy_project_items_are_matched_and_kept():
    summary = {"current_projects": ["Recon", {"name": "Atlas", "role": "lead"}]}

    converted = ok(summary, {"op": "set", "path": "current_projects[].status",
                             "match": {"project_name": "recon"}, "value": "active"})
    assert converted.summary["current_projects"][0] == {"project_name": "Recon", "status": "active"}
    assert su.I_LEGACY_ITEM_CONVERTED in codes(converted.info)
    assert summary["current_projects"][0] == "Recon"

    aliased = ok(summary, {"op": "set", "path": "current_projects[].user_role",
                           "match": {"project_name": "Atlas"}, "value": "Architect"})
    assert aliased.summary["current_projects"][1] == {
        "name": "Atlas", "role": "Architect", "user_role": "Architect",
    }

    merged = ok(summary, {"op": "add", "path": "current_projects",
                          "value": {"project_name": "Atlas", "description": "Search"}})
    assert len(merged.summary["current_projects"]) == 2
    assert merged.summary["current_projects"][1]["description"] == "Search"

    removed = ok(summary, {"op": "remove", "path": "current_projects",
                           "match": {"project_name": "Recon"}})
    assert removed.summary["current_projects"] == [{"name": "Atlas", "role": "lead"}]


# ---------------------------------------------------------------------------
# Object arrays inside sections
# ---------------------------------------------------------------------------

def test_proficiency_items_merge_partially():
    summary = ok(base(), {"op": "add", "path": "professional_experience.proficiency",
                          "value": {"subject": "Python", "level": "advanced"}}).summary
    summary = ok(summary, {"op": "add", "path": "professional_experience.proficiency",
                           "value": {"subject": "python", "years": 8}}).summary
    assert summary["professional_experience"]["proficiency"] == [
        {"subject": "Python", "level": "advanced", "years": 8},
    ]
    assert error_code(summary, {"op": "add", "path": "professional_experience.proficiency",
                                "value": {"subject": "Python", "level": "expert"}}) == su.E_CONFLICT
    corrected = ok(summary, {"op": "set", "path": "professional_experience.proficiency[].level",
                             "match": {"subject": "Python"}, "value": "expert"})
    assert corrected.summary["professional_experience"]["proficiency"][0]["level"] == "expert"
    assert corrected.summary["professional_experience"]["ai_experience_years"] == 3


def test_employment_history_uses_composite_identity():
    summary = ok(base(), {"op": "add", "path": "professional_experience.employment_history",
                          "value": {"company": "Infosys", "title": "Developer"}}).summary
    result = ok(summary, {"op": "set",
                          "path": "professional_experience.employment_history[].end_date",
                          "match": {"company": "infosys", "title": "developer"},
                          "value": "2021-03"})
    assert result.summary["professional_experience"]["employment_history"] == [
        {"company": "Infosys", "title": "Developer", "end_date": "2021-03"},
    ]
    assert error_code(summary, {"op": "add", "path": "professional_experience.employment_history",
                                "value": {"company": "TCS"}}) == su.E_MISSING_IDENTITY
    assert error_code(summary, {"op": "set",
                                "path": "professional_experience.employment_history[].end_date",
                                "match": {"company": "Infosys"},
                                "value": "2021"}) == su.E_INVALID_MATCH


def test_team_people_lists_merge_and_never_store_contact_details():
    result = ok(base(), {"op": "add", "path": "team_structure.teammates", "value": [
        {"name": "Priya", "role": "QA Engineer"}, {"name": "priya"},
    ]})
    assert result.summary["team_structure"]["teammates"] == [{"name": "Priya", "role": "QA Engineer"}]

    assert error_code(base(), {"op": "add", "path": "team_structure.teammates",
                               "value": {"name": "Ravi", "email": "ravi@corp.example"}}
                      ) == su.E_EXCLUDED_KEY
    assert error_code(base(), {"op": "add", "path": "team_structure.stakeholders",
                               "value": {"name": "Ravi", "relationship": "call +91 98765 43210"}}
                      ) == su.E_EXCLUDED_VALUE


# ---------------------------------------------------------------------------
# Legacy and unrelated data are preserved
# ---------------------------------------------------------------------------

def test_unregistered_and_legacy_data_survive_updates():
    result = ok(base(),
                {"op": "set", "path": "profile.designation", "value": "Lead Engineer"},
                {"op": "add", "path": "technical_skills", "value": "Kafka"},
                {"op": "remove", "path": "response_preferences.general"})
    summary = result.summary
    assert summary["profile"]["favourite_editor"] == "vim"
    assert summary["legacy_root"] == "kept"
    assert summary["current_projects"][0]["legacy_flag"] is True
    assert summary["professional_experience"]["ai_experience_years"] == 3
    assert "general" not in summary["response_preferences"]


def test_stored_values_of_another_type_are_left_alone():
    summary = {"profile": {"languages": "English"}}
    assert error_code(summary, {"op": "add", "path": "profile.languages",
                                "value": "Hindi"}) == su.E_STORED_TYPE
    summary = {"profile": "Backend developer"}
    assert error_code(summary, {"op": "set", "path": "profile.name",
                                "value": "Sandip"}) == su.E_STORED_TYPE


def test_result_stays_compatible_with_existing_normalisation():
    example = reg.build_example_summary()
    result = ok(example,
                {"op": "add", "path": "technical_skills", "value": "Kafka"},
                {"op": "set", "path": "team_structure.manager", "value": "Anita Rao"},
                {"op": "add", "path": "additional_information", "value": "Works across two time zones"})
    assert user_summary._normalize_summary(deepcopy(result.summary)) == result.summary
    assert {a.status for a in reg.audit_summary(result.summary)} == {reg.AUDIT_AUTHORITATIVE}


def test_updates_are_deterministic_and_idempotent():
    ops = [{"op": "add", "path": "technical_skills", "value": ["Kafka", "Python"]},
           {"op": "add", "path": "current_projects", "value": {"project_name": "Recon"}}]
    first = ok(base(), *ops)
    again = ok(base(), *ops)
    assert first.summary == again.summary and first.info == again.info
    repeat = ok(first.summary, *ops)
    assert repeat.summary == first.summary and not repeat.changed


# ---------------------------------------------------------------------------
# Invalid updates
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("op, code", [
    ({"op": "set", "path": "profile.favourite_ide", "value": "vim"}, su.E_UNKNOWN_PATH),
    ({"op": "set", "path": "skills", "value": ["Python"]}, su.E_UNKNOWN_PATH),
    ({"op": "set", "path": "profile.email", "value": "x"}, su.E_EXCLUDED_KEY),
    ({"op": "set", "path": "team_structure.manager_email", "value": "x"}, su.E_EXCLUDED_KEY),
    ({"op": "add", "path": "profile.notes", "value": "Mail me at s@corp.example"},
     su.E_EXCLUDED_VALUE),
    ({"op": "add", "path": "profile.notes", "value": "PAN ABCDE1234F"}, su.E_EXCLUDED_VALUE),
    ({"op": "set", "path": "profile.name", "value": 42}, su.E_INVALID_TYPE),
    ({"op": "set", "path": "profile.name", "value": None}, su.E_INVALID_TYPE),
    ({"op": "set", "path": "professional_experience.years_of_experience", "value": True},
     su.E_INVALID_TYPE),
    ({"op": "set", "path": "professional_experience.years_of_experience",
      "value": float("nan")}, su.E_INVALID_TYPE),
    ({"op": "add", "path": "technical_skills", "value": [{"name": "Python"}]}, su.E_INVALID_TYPE),
    ({"op": "set", "path": "profile.name", "value": "   "}, su.E_EMPTY_VALUE),
    ({"op": "add", "path": "technical_skills", "value": []}, su.E_EMPTY_VALUE),
    ({"op": "set", "path": "profile.login_id", "value": "x"}, su.E_APPLICATION_OWNED),
    ({"op": "set", "path": "professional_experience.manager", "value": "x"}, su.E_MIRROR_PATH),
    ({"op": "set", "path": "profile", "value": {"name": "x"}}, su.E_CONTAINER_PATH),
    ({"op": "add", "path": "profile.general_profile", "value": "x"}, su.E_LEGACY_FIELD),
    ({"op": "set", "path": "professional_experience.ai_experience_years", "value": 4},
     su.E_LEGACY_FIELD),
    ({"op": "replace", "path": "profile.name", "value": "x"}, su.E_UNSUPPORTED_OP),
    ({"op": "set", "path": "profile.name", "value": "x", "why": "y"}, su.E_INVALID_FORMAT),
    ({"op": "set", "path": "", "value": "x"}, su.E_INVALID_FORMAT),
    ("set profile.name", su.E_INVALID_FORMAT),
    ({"op": "set", "path": "profile.name"}, su.E_MISSING_VALUE),
    ({"op": "add", "path": "profile.name", "value": "x", "match": {"name": "x"}},
     su.E_INVALID_MATCH),
    ({"op": "set", "path": "current_projects[].status", "value": "x"}, su.E_INVALID_MATCH),
    ({"op": "set", "path": "current_projects[].status", "match": {"status": "active"},
      "value": "x"}, su.E_INVALID_MATCH),
    ({"op": "set", "path": "current_projects[].status", "match": {"project_name": ""},
      "value": "x"}, su.E_INVALID_MATCH),
    ({"op": "set", "path": "current_projects[].status", "match": {"project_name": "Nope"},
      "value": "x"}, su.E_NO_MATCH),
    ({"op": "remove", "path": "current_projects"}, su.E_INVALID_MATCH),
    ({"op": "remove", "path": "current_projects", "match": {"project_name": "Apex"},
      "value": "x"}, su.E_UNEXPECTED_VALUE),
    ({"op": "add", "path": "current_projects", "value": {"user_role": "x"}},
     su.E_MISSING_IDENTITY),
    ({"op": "add", "path": "current_projects", "value": {"project_name": "X", "budget": "1M"}},
     su.E_UNKNOWN_ITEM_KEY),
    ({"op": "add", "path": "current_projects", "value": "Apex"}, su.E_INVALID_TYPE),
    ({"op": "set", "path": "current_projects", "match": {"project_name": "Apex"},
      "value": {"project_name": "Other"}}, su.E_IDENTITY_FIELD),
    ({"op": "remove", "path": "current_projects[].project_name",
      "match": {"project_name": "Apex"}}, su.E_IDENTITY_FIELD),
    ({"op": "move", "path": "team_structure.teammates", "match": {"name": "x"},
      "to": "previous_projects"}, su.E_UNSUPPORTED_OP),
    ({"op": "move", "path": "current_projects", "match": {"project_name": "Apex"},
      "to": "current_projects"}, su.E_INVALID_FORMAT),
    ({"op": "set", "path": "profile.name", "value": "x", "to": "y"}, su.E_INVALID_FORMAT),
])
def test_invalid_operations_are_rejected(op, code):
    assert error_code(base(), op) == code


def test_ambiguous_match_is_rejected():
    summary = {"current_projects": [{"project_name": "Apex"}, {"project_name": "apex"}]}
    assert error_code(summary, {"op": "set", "path": "current_projects[].status",
                                "match": {"project_name": "Apex"},
                                "value": "active"}) == su.E_AMBIGUOUS_MATCH


@pytest.mark.parametrize("update", [
    None, [], "operations", {"operations": []}, {"operations": "x"},
    {"ops": [{"op": "set", "path": "profile.name", "value": "x"}]},
    {"operations": [{"op": "set", "path": "profile.name", "value": "x"}], "dry_run": True},
])
def test_invalid_update_shapes_are_rejected(update):
    result = su.apply_profile_update(base(), update)
    assert not result.accepted
    assert codes(result.errors) == [su.E_INVALID_FORMAT]
    assert result.summary == base()


def test_invalid_summary_is_rejected():
    result = su.apply_profile_update(["not", "a", "summary"], {"operations": []})
    assert not result.accepted and codes(result.errors) == [su.E_INVALID_FORMAT]


def test_update_is_atomic_and_reports_every_error():
    original = base()
    result = run(original,
                 {"op": "set", "path": "profile.designation", "value": "Lead Engineer"},
                 {"op": "set", "path": "profile.hobby", "value": "chess"},
                 {"op": "add", "path": "technical_skills", "value": "Kafka"},
                 {"op": "set", "path": "profile.login_id", "value": "other"})
    assert not result.accepted and not result.changed
    assert result.summary == base() and original == base()
    assert [(e.index, e.code) for e in result.errors] == [
        (1, su.E_UNKNOWN_PATH), (3, su.E_APPLICATION_OWNED),
    ]
    assert su.validate_profile_update(base(), {"operations": [
        {"op": "set", "path": "profile.hobby", "value": "chess"},
    ]})[0].code == su.E_UNKNOWN_PATH


# ---------------------------------------------------------------------------
# Value exclusion and independence
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, rule", [
    ("reach me at sandip@corp.example", "contact_details"),
    ("+91 98765 43210", "contact_details"),
    ("(022) 2345-678901", "contact_details"),
    ("linkedin.com/in/sandip", "contact_details"),
    ("PAN ABCDE1234F", "personal_identifiers"),
    ("Aadhaar 1234 5678 9012", "personal_identifiers"),
])
def test_excluded_values_are_detected(text, rule):
    assert reg.excluded_rule_for_value(text) == rule


@pytest.mark.parametrize("text", [
    "2019-2021", "2023-04-15", "Worked there 2016 to 2021", "Team of 12",
    "Cut settlement breaks by 40%", "Python 3.12", "Q3 2025 release", 1234567890,
])
def test_professional_values_are_not_excluded(text):
    assert reg.excluded_rule_for_value(text) is None


def test_helper_depends_only_on_the_registry():
    tree = ast.parse(inspect.getsource(su))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
            imported.update(f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    project = {name for name in imported if name == "app" or name.startswith("app.")}
    assert project == {"app.features.memory.summaries",
                       "app.features.memory.summaries.summary_registry"}
    assert not any(name.split(".")[0] in {"redis", "oracledb", "llm_client"} for name in imported)

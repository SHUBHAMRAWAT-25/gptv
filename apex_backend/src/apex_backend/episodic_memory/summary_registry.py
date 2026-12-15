"""Semantic field registry for the EM_USER_SUMMARY profile JSON.

This module is the single description of what each field of the typed user
summary means: its authoritative JSON path, semantic description, accepted
JSON types, aliases, examples, overlaps with other fields, and where
information goes when no field fits.

It is deliberately standalone. Nothing in the prompt, merge, retrieval,
Redis or Oracle code imports it yet; tests/test_summary_registry.py keeps it
consistent with that code (user_summary.py, oracle_dal.py, memory_manager.py).

Contract rules encoded here:

* The 10 existing sections of ``_DEFAULT_SUMMARY`` keep their names, order
  and container types. ``_merge_profile_facts_into_summary`` replaces a
  section of the wrong type with an empty one, so a type change would erase
  stored data.
* The only new top-level key is ``additional_information``, the fallback for
  relevant professional information that fits no section.
* Registered paths are closed: writers never invent keys. Information that
  fits no field goes to the matching section's ``notes`` list, else to
  ``additional_information``.
* Contact details (of the user or anyone else), personal identifiers,
  credentials and personal-life details are excluded: no field holds them and
  writers must not store them.
* Backward compatibility: aliases map legacy and extracted keys to
  authoritative paths. Values already stored under aliases, unregistered keys
  or excluded keys are never deleted or rewritten by this contract.

Path syntax: dot-separated keys; ``[]`` after a key means "each item of this
array", e.g. ``current_projects[].project_name``.
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple

REGISTRY_VERSION = 1

# --------------------------------------------------------------------------
# Vocabulary
# --------------------------------------------------------------------------

# JSON types a value may have.
STRING = "string"
NUMBER = "number"
BOOLEAN = "boolean"
OBJECT = "object"
ARRAY = "array"
JSON_TYPES = frozenset({STRING, NUMBER, BOOLEAN, OBJECT, ARRAY})

# Field status.
EXISTING = "existing"  # already written or read by current code
NEW = "new"            # introduced by this contract
LEGACY = "legacy"      # kept for stored data and current readers; new
                       # information goes to the field named in ``prefer``

# Persona-fact categories, as the summary flatteners assign them from the
# top-level section (oracle_dal._persona_facts_from_summary_row and
# user_summary._fact_category).
CAT_PERSONAL = "personal_details"
CAT_TECH_STACK = "tech_stack"
CAT_PREFERENCES = "preferences"
CAT_PROJECTS = "projects"
CAT_EXPERTISE = "expertise_areas"
CAT_WORK_CONTACTS = "work_contacts"
CAT_OTHER = "other"

# Alias kinds.
ALIAS_LEGACY_TOP_LEVEL = "legacy_top_level"  # old top-level key of a stored summary
ALIAS_STORED_PATH = "stored_path"            # nested path found in stored summaries
ALIAS_FACT_KEY = "fact_key"                  # flat persona-fact key from extraction
ALIAS_FACT_KEY_PREFIX = "fact_key_prefix"    # persona-fact key prefix, e.g. project_<slug>
ALIAS_KINDS = (
    ALIAS_LEGACY_TOP_LEVEL,
    ALIAS_STORED_PATH,
    ALIAS_FACT_KEY,
    ALIAS_FACT_KEY_PREFIX,
)

NOTES_KEY = "notes"
FALLBACK_SECTION = "additional_information"

DATE_FORMAT_HINT = (
    "Partial ISO 8601 (YYYY, YYYY-MM or YYYY-MM-DD). When the user gives a "
    "relative or vague date and no reference date is known, keep their wording."
)
AMOUNT_FORMAT_HINT = (
    "A number when the user states an exact figure; otherwise the user's "
    "wording as a string (\"5+\", \"about 3\"), so nothing is lost."
)
# Prompt flattening joins list items with ", ", so items stay short clauses.
NOTE_FORMAT_HINT = (
    "One short, self-contained statement per item, in the user's terms, "
    "without a trailing full stop."
)


# --------------------------------------------------------------------------
# Specs
# --------------------------------------------------------------------------

@dataclass(frozen=True, eq=False)
class FieldSpec:
    """One authoritative JSON path of the summary."""

    path: str
    description: str
    types: Tuple[str, ...]
    examples: Tuple[Any, ...]
    item_types: Tuple[str, ...] = ()
    legacy_item_types: Tuple[str, ...] = ()  # accepted when read, never written
    status: str = NEW
    identity: bool = False           # identifies an item of an object array
    mirror_of: Optional[str] = None  # copy kept equal to another field
    prefer: Optional[str] = None     # for LEGACY fields: where new info goes
    model_writable: bool = True      # False: set by the application only
    suggested_values: Tuple[str, ...] = ()  # advisory; free text still accepted
    format_hint: Optional[str] = None

    @property
    def section(self) -> str:
        return _strip_brackets(self.path.split(".", 1)[0])

    @property
    def name(self) -> str:
        return _strip_brackets(self.path.rsplit(".", 1)[-1])

    @property
    def parent(self) -> Optional[str]:
        if "." not in self.path:
            return None
        return _strip_brackets(self.path.rsplit(".", 1)[0])

    @property
    def is_item_field(self) -> bool:
        """True when the field belongs to each item of an object array."""
        return "[]" in self.path


@dataclass(frozen=True)
class SectionSpec:
    """One top-level key of the summary."""

    name: str
    container: str          # OBJECT or ARRAY
    persona_category: str
    description: str
    core: bool              # one of the 10 sections of _DEFAULT_SUMMARY
    notes_path: Optional[str]  # where unmatched facts about this section go


@dataclass(frozen=True)
class AliasSpec:
    """A key or path that means the same as an authoritative path."""

    alias: str
    kind: str
    target: str
    note: str = ""


@dataclass(frozen=True)
class OverlapRule:
    """How to choose between fields whose meanings are close."""

    id: str
    paths: Tuple[str, ...]
    preferred: Optional[str]
    guidance: str


@dataclass(frozen=True)
class ExclusionRule:
    """Information that must not be stored in the summary."""

    id: str
    description: str
    tokens: Tuple[str, ...]      # match as whole "_"-separated token runs
    exact_keys: Tuple[str, ...]  # match only as the whole key
    examples: Tuple[str, ...]


@dataclass(frozen=True)
class PathAudit:
    """Classification of one stored leaf by audit_summary()."""

    path: str                 # concrete path, e.g. current_projects[0].project_name
    registry_path: str        # normalised path, e.g. current_projects[].project_name
    status: str               # authoritative | alias | excluded | unregistered
    target: Optional[str] = None  # authoritative path, for aliases
    rule: Optional[str] = None    # exclusion rule id, for excluded paths


AUDIT_AUTHORITATIVE = "authoritative"
AUDIT_ALIAS = "alias"
AUDIT_EXCLUDED = "excluded"
AUDIT_UNREGISTERED = "unregistered"

# Every audited status is kept as stored. Exclusion and the closed key set
# govern new writes only; this contract never deletes existing information.
PRESERVE_EXISTING_VALUES = True


def _strip_brackets(token: str) -> str:
    return token[:-2] if token.endswith("[]") else token


def _f(path: str, description: str, types: Tuple[str, ...], *examples: Any, **kw: Any) -> FieldSpec:
    return FieldSpec(path=path, description=description, types=types, examples=examples, **kw)


S = (STRING,)
N_OR_S = (NUMBER, STRING)
A = (ARRAY,)
O = (OBJECT,)
STR_ITEMS = {"item_types": (STRING,)}
OBJ_ITEMS = {"item_types": (OBJECT,)}


def _notes(section_path: str, subject: str, example: str) -> FieldSpec:
    return _f(
        f"{section_path}.{NOTES_KEY}",
        f"Relevant facts about {subject} that have no registered field.",
        A,
        [example],
        format_hint=NOTE_FORMAT_HINT,
        **STR_ITEMS,
    )


# --------------------------------------------------------------------------
# Sections
# --------------------------------------------------------------------------

_SECTION_LIST: Tuple[SectionSpec, ...] = (
    SectionSpec("profile", OBJECT, CAT_PERSONAL,
                "Who the user is professionally: identity, current position and work base.",
                True, "profile.notes"),
    SectionSpec("technical_skills", ARRAY, CAT_TECH_STACK,
                "Technologies, languages, tools and techniques the user knows or has used.",
                True, None),
    SectionSpec("technical_preferences", OBJECT, CAT_PREFERENCES,
                "Technical choices the user favours when given the option.",
                True, "technical_preferences.notes"),
    SectionSpec("response_preferences", OBJECT, CAT_PREFERENCES,
                "How the assistant should answer this user.",
                True, "response_preferences.notes"),
    SectionSpec("current_projects", ARRAY, CAT_PROJECTS,
                "Concrete pieces of work the user is doing now or has planned.",
                True, "current_projects[].notes"),
    SectionSpec("previous_projects", ARRAY, CAT_PROJECTS,
                "Concrete pieces of work the user has finished or left.",
                True, "previous_projects[].notes"),
    SectionSpec("professional_experience", OBJECT, CAT_EXPERTISE,
                "Background and qualifications: experience, history, education, expertise.",
                True, "professional_experience.notes"),
    SectionSpec("team_structure", OBJECT, CAT_WORK_CONTACTS,
                "The people the user works with, by name and role only.",
                True, "team_structure.notes"),
    SectionSpec("constraints", ARRAY, CAT_OTHER,
                "Limits imposed on the user's work by the organisation, regulation, "
                "budget or environment. Not chosen by the user.",
                True, None),
    SectionSpec("professional_goals", ARRAY, CAT_OTHER,
                "Outcomes the user wants to reach in future.",
                True, None),
    SectionSpec(FALLBACK_SECTION, ARRAY, CAT_OTHER,
                "Relevant professional facts that fit no section and no section's notes.",
                False, None),
)

SECTIONS: Mapping[str, SectionSpec] = MappingProxyType({s.name: s for s in _SECTION_LIST})
CORE_SECTION_ORDER: Tuple[str, ...] = tuple(s.name for s in _SECTION_LIST if s.core)
SECTION_ORDER: Tuple[str, ...] = tuple(s.name for s in _SECTION_LIST)
PROJECT_SECTIONS: Tuple[str, ...] = ("current_projects", "previous_projects")

# _replace_nested_summary_values() rewrites these keys at any depth inside
# these sections when the user corrects their manager, so they may be used
# only by the paths in RESERVED_KEY_PATHS.
RESERVED_KEY_SCOPE: Tuple[str, ...] = ("professional_experience", "team_structure")
RESERVED_MANAGER_KEYS = frozenset(
    {"manager", "manager_name", "manager_role", "manager_designation"}
)
RESERVED_KEY_PATHS = frozenset({
    "team_structure.manager",
    "team_structure.manager_role",
    "professional_experience.manager",
    "professional_experience.manager_role",
})


# --------------------------------------------------------------------------
# Fields
# --------------------------------------------------------------------------

def _project_fields(section: str, statuses: Tuple[str, ...], status_example: str,
                    example_name: str) -> List[FieldSpec]:
    item = f"{section}[]"
    done = section == "previous_projects"
    return [
        _f(section,
           ("Projects the user has finished, cancelled or handed over."
            if done else
            "Projects the user is doing now, has planned or has paused."),
           A,
           [{"project_name": example_name}],
           status=EXISTING,
           legacy_item_types=(STRING,),
           **OBJ_ITEMS),
        _f(f"{item}.project_name",
           "Name of the project. Identifies the item; matched case-insensitively. "
           "A legacy plain-string item means {\"project_name\": <string>}.",
           S, example_name, status=EXISTING, identity=True),
        _f(f"{item}.description", "What the project is and does.", S,
           "Episodic memory service for the chat assistant"
           if not done else "Nightly reconciliation of card settlements"),
        _f(f"{item}.user_role",
           "The user's role on this project. Not their job title.",
           S, "Tech lead"),
        _f(f"{item}.status", "Where the project stands.", S, status_example,
           suggested_values=statuses),
        _f(f"{item}.technologies",
           "Technologies used on this project. Add to technical_skills only "
           "when the user also claims the skill.",
           A, ["Redis", "Oracle"] if not done else ["Spark"], **STR_ITEMS),
        _f(f"{item}.client", "Internal or external client of the project.", S,
           "Retail Banking" if not done else "Cards Division"),
        _f(f"{item}.start_date", "When the user's work on the project started.", S,
           "2025-03" if not done else "2022",
           format_hint=DATE_FORMAT_HINT),
        _f(f"{item}.end_date", "When the project ended or is due to end.", S,
           "2026-06" if not done else "2024-01",
           format_hint=DATE_FORMAT_HINT),
        _f(f"{item}.outcome", "Result of the project.", S,
           "Pilot running with two teams" if not done else "Cut settlement breaks by 40%"),
        _notes(item, "this project",
               "Uses a shared staging cluster" if not done else "Handed over to the support team"),
    ]


def _person_list(path: str, description: str, example: Dict[str, str],
                 extra: Tuple[FieldSpec, ...] = ()) -> List[FieldSpec]:
    return [
        _f(path, description + " Names and roles only; never contact details.",
           A, [example], **OBJ_ITEMS),
        _f(f"{path}[].name", "Person's name as the user gives it. Identifies the item.",
           S, example["name"], identity=True),
        _f(f"{path}[].role", "Person's job title or function.", S, example["role"]),
        *extra,
    ]


_FIELD_LIST: List[FieldSpec] = [
    # ---- profile ---------------------------------------------------------
    _f("profile", SECTIONS["profile"].description, O,
       {"name": "Sandip Kulkarni", "designation": "Senior Data Engineer"},
       status=EXISTING),
    _f("profile.login_id",
       "Application login identifier. Set by the application on every write; "
       "never extracted, invented or changed.",
       S, "sandip.k", status=EXISTING, model_writable=False),
    _f("profile.name", "Full name as the user states it.", S,
       "Sandip Kulkarni", status=EXISTING),
    _f("profile.preferred_name",
       "How the user wants to be addressed, when different from name.",
       S, "Sandy"),
    _f("profile.designation",
       "Current job title. Past titles go to employment_history; a role on one "
       "project goes to that project's user_role.",
       S, "Senior Data Engineer", status=EXISTING),
    _f("profile.company", "Current employer or organisation.", S,
       "BGN Technologies", status=EXISTING),
    _f("profile.department", "Unit or function of the organisation the user belongs to.",
       S, "Digital Banking", status=EXISTING),
    _f("profile.location",
       "City, region or country the user works from. Work base only; never a "
       "home or postal address.",
       S, "Pune, India", status=EXISTING),
    _f("profile.timezone", "Working timezone, as the user states it.", S,
       "IST", "Asia/Kolkata"),
    _f("profile.work_arrangement", "Where the user works.", S, "hybrid",
       suggested_values=("onsite", "hybrid", "remote")),
    _f("profile.languages", "Human languages the user works in.", A,
       ["English", "Marathi"], **STR_ITEMS),
    _f("profile.professional_interests",
       "Professional topics the user follows without committing to them as goals.",
       A, ["LLM evaluation"], **STR_ITEMS),
    _f("profile.general_profile",
       "Legacy free-text description of the user. Kept as written; never split "
       "into fields.",
       S, "Backend developer with eight years in banking",
       status=LEGACY, prefer="profile.notes"),
    _notes("profile", "the user's identity or position", "Joined the current company in 2021"),

    # ---- technical_skills -----------------------------------------------
    _f("technical_skills",
       SECTIONS["technical_skills"].description +
       " One skill per item, as the user names it, without qualifiers; "
       "proficiency goes to professional_experience.proficiency.",
       A, ["Python", "Oracle PL/SQL", "FastAPI"], status=EXISTING, **STR_ITEMS),

    # ---- technical_preferences ------------------------------------------
    _f("technical_preferences", SECTIONS["technical_preferences"].description, O,
       {"preferred_frameworks": ["FastAPI"]}, status=EXISTING),
    _f("technical_preferences.general",
       "Legacy free-text technical preference.", S, "Prefers typed Python",
       status=LEGACY, prefer="technical_preferences.notes"),
    _f("technical_preferences.preferred_languages",
       "Programming languages the user chooses when free to.", A, ["Python"], **STR_ITEMS),
    _f("technical_preferences.preferred_frameworks",
       "Frameworks and libraries the user chooses when free to.", A, ["FastAPI"], **STR_ITEMS),
    _f("technical_preferences.preferred_databases",
       "Databases and data stores the user chooses when free to.", A, ["PostgreSQL"], **STR_ITEMS),
    _f("technical_preferences.preferred_platforms",
       "Cloud, operating-system or deployment platforms the user chooses.",
       A, ["Linux", "Azure"], **STR_ITEMS),
    _f("technical_preferences.preferred_tools",
       "Editors, CI, testing and other tools the user chooses.",
       A, ["VS Code", "pytest"], **STR_ITEMS),
    _f("technical_preferences.coding_conventions",
       "Standards the user applies to code.", A,
       ["type hints everywhere", "PEP 8"], **STR_ITEMS),
    _notes("technical_preferences", "the user's technical choices",
           "Avoids ORMs for reporting queries"),

    # ---- response_preferences -------------------------------------------
    _f("response_preferences", SECTIONS["response_preferences"].description, O,
       {"length": "concise"}, status=EXISTING),
    _f("response_preferences.general",
       "Legacy free-text answer preference.", S, "Short answers with examples",
       status=LEGACY, prefer="response_preferences.notes"),
    _f("response_preferences.response_language", "Language replies should be in.",
       S, "English"),
    _f("response_preferences.tone", "Register of replies.", S, "formal",
       suggested_values=("formal", "neutral", "casual")),
    _f("response_preferences.length", "Length or level of detail of replies.", S,
       "concise", suggested_values=("concise", "balanced", "detailed")),
    _f("response_preferences.format", "Layout preferences for replies.", A,
       ["bullet points", "code first"], **STR_ITEMS),
    _notes("response_preferences", "how the assistant should answer", "Never use emojis"),

    # ---- projects --------------------------------------------------------
    *_project_fields("current_projects", ("active", "planned", "on_hold"),
                     "active", "Apex Memory Service"),
    *_project_fields("previous_projects", ("completed", "cancelled", "handed_over"),
                     "completed", "Settlement Recon"),

    # ---- professional_experience ----------------------------------------
    _f("professional_experience", SECTIONS["professional_experience"].description, O,
       {"years_of_experience": 8}, status=EXISTING),
    _f("professional_experience.years_of_experience",
       "Total professional experience in years.", N_OR_S, 8, "5+",
       status=EXISTING, format_hint=AMOUNT_FORMAT_HINT),
    _f("professional_experience.ai_experience_years",
       # Kept because summary_to_text reads it.
       "Legacy: years of AI experience.",
       N_OR_S, 3, status=LEGACY, prefer="professional_experience.proficiency",
       format_hint=AMOUNT_FORMAT_HINT),
    _f("professional_experience.domain_expertise",
       "Business or subject areas the user knows. Not technologies.",
       A, ["Payments", "KYC compliance"], **STR_ITEMS),
    _f("professional_experience.proficiency",
       "Level and/or years for one skill or area.", A,
       [{"subject": "Python", "level": "expert", "years": 8}], **OBJ_ITEMS),
    _f("professional_experience.proficiency[].subject",
       "The skill or area. Identifies the item.", S, "Python", identity=True),
    _f("professional_experience.proficiency[].level", "Self-described level.", S,
       "expert", suggested_values=("beginner", "intermediate", "advanced", "expert")),
    _f("professional_experience.proficiency[].years", "Years with this skill or area.",
       N_OR_S, 8, format_hint=AMOUNT_FORMAT_HINT),
    _f("professional_experience.employment_history",
       "Past employers and the roles held there. The current employer and title "
       "stay in profile. Items never carry manager keys.",
       A, [{"company": "Infosys", "title": "Developer"}], **OBJ_ITEMS),
    _f("professional_experience.employment_history[].company",
       "Past employer. Identifies the item together with title.", S, "Infosys",
       identity=True),
    _f("professional_experience.employment_history[].title",
       "Title held at that employer. Identifies the item together with company.",
       S, "Developer", identity=True),
    _f("professional_experience.employment_history[].start_date", "Start of the role.",
       S, "2016", format_hint=DATE_FORMAT_HINT),
    _f("professional_experience.employment_history[].end_date", "End of the role.",
       S, "2021-03", format_hint=DATE_FORMAT_HINT),
    _f("professional_experience.employment_history[].summary",
       "What the user did in that role.", S, "Built core banking batch jobs"),
    _f("professional_experience.education", "Degrees and formal education.", A,
       [{"degree": "B.E.", "field": "Computer Science"}], **OBJ_ITEMS),
    _f("professional_experience.education[].degree", "Degree or qualification. Identifies the item.",
       S, "B.E.", identity=True),
    _f("professional_experience.education[].field", "Field of study.", S, "Computer Science"),
    _f("professional_experience.education[].institution", "Awarding institution.", S,
       "University of Pune"),
    _f("professional_experience.education[].year", "Year awarded.", N_OR_S, "2015",
       format_hint=DATE_FORMAT_HINT),
    _f("professional_experience.certifications", "Professional certifications.", A,
       [{"name": "AWS Solutions Architect Associate", "year": "2023"}], **OBJ_ITEMS),
    _f("professional_experience.certifications[].name", "Certification name. Identifies the item.",
       S, "AWS Solutions Architect Associate", identity=True),
    _f("professional_experience.certifications[].issuer", "Issuing body.", S, "AWS"),
    _f("professional_experience.certifications[].year", "Year obtained.", N_OR_S, "2023",
       format_hint=DATE_FORMAT_HINT),
    _f("professional_experience.achievements", "Awards and notable results.", A,
       ["Patent on a deduplication algorithm"], **STR_ITEMS),
    _f("professional_experience.work_style",
       "How the user works: habits, rhythms, collaboration. Not how the "
       "assistant should answer.",
       A, ["prefers async communication", "two-week sprints"], **STR_ITEMS),
    _f("professional_experience.manager",
       # Kept because summary_to_text reads it.
       "Copy of team_structure.manager. Always equal to it.",
       S, "Hemang Gor", status=EXISTING, mirror_of="team_structure.manager"),
    _f("professional_experience.manager_role",
       "Copy of team_structure.manager_role. Always equal to it.",
       S, "Engineering Manager", status=EXISTING, mirror_of="team_structure.manager_role"),
    _notes("professional_experience", "the user's background", "Mentors two junior engineers"),

    # ---- team_structure --------------------------------------------------
    _f("team_structure", SECTIONS["team_structure"].description, O,
       {"team": "Platform Squad", "manager": "Hemang Gor"}, status=EXISTING),
    _f("team_structure.team", "Immediate group the user works in day to day.", S,
       "Platform Squad", status=EXISTING),
    _f("team_structure.team_size", "Headcount of that group.", N_OR_S, 6,
       format_hint=AMOUNT_FORMAT_HINT),
    _f("team_structure.manager",
       "Authoritative name of the user's direct manager.", S, "Hemang Gor",
       status=EXISTING),
    _f("team_structure.manager_role", "Job title of the direct manager.", S,
       "Engineering Manager", status=EXISTING),
    _f("team_structure.skip_level_manager", "Name of the manager's manager.", S,
       "Anita Rao"),
    *_person_list("team_structure.teammates", "Peers in the user's team.",
                  {"name": "Priya", "role": "QA Engineer"}),
    *_person_list("team_structure.direct_reports", "People who report to the user.",
                  {"name": "Rahul", "role": "Data Engineer"}),
    *_person_list(
        "team_structure.stakeholders",
        "People outside the team the user works with, such as product owners, "
        "HR partners or client leads.",
        {"name": "Ravi", "role": "Product Owner", "relationship": "owns the roadmap"},
        extra=(
            _f("team_structure.stakeholders[].relationship",
               "How this person relates to the user's work.", S, "owns the roadmap"),
        ),
    ),
    _notes("team_structure", "the user's team", "Team is split across Pune and London"),

    # ---- constraints / goals / fallback ---------------------------------
    _f("constraints", SECTIONS["constraints"].description, A,
       ["Must deploy on-prem only", "Customer data cannot leave India"],
       status=EXISTING, **STR_ITEMS),
    _f("professional_goals", SECTIONS["professional_goals"].description, A,
       ["Move into an ML architect role"], status=EXISTING, **STR_ITEMS),
    _f(FALLBACK_SECTION,
       SECTIONS[FALLBACK_SECTION].description + " One statement per item.",
       A, ["Company is migrating to SAP S/4HANA in 2027"],
       format_hint=NOTE_FORMAT_HINT, **STR_ITEMS),
]

FIELDS: Mapping[str, FieldSpec] = MappingProxyType({f.path: f for f in _FIELD_LIST})


def _children_index() -> Mapping[str, Tuple[str, ...]]:
    index: Dict[str, List[str]] = {}
    for spec in _FIELD_LIST:
        if spec.parent is not None:
            index.setdefault(spec.parent, []).append(spec.path)
    return MappingProxyType({key: tuple(value) for key, value in index.items()})


CHILDREN: Mapping[str, Tuple[str, ...]] = _children_index()


# --------------------------------------------------------------------------
# Aliases
# --------------------------------------------------------------------------

def _aliases(kind: str, target: str, *names: str, note: str = "") -> List[AliasSpec]:
    return [AliasSpec(alias=name, kind=kind, target=target, note=note) for name in names]


_ALIAS_LIST: List[AliasSpec] = [
    # user_summary._LEGACY_SUMMARY_KEYS
    *_aliases(ALIAS_LEGACY_TOP_LEVEL, "profile.name", "Name"),
    *_aliases(ALIAS_LEGACY_TOP_LEVEL, "profile.general_profile", "GeneralProfile"),
    *_aliases(ALIAS_LEGACY_TOP_LEVEL, "response_preferences.general", "Preference"),
    *_aliases(ALIAS_LEGACY_TOP_LEVEL, "technical_preferences.general", "TechnicalPreference"),
    *_aliases(ALIAS_LEGACY_TOP_LEVEL, "current_projects", "CurrentWork"),
    *_aliases(ALIAS_LEGACY_TOP_LEVEL, "previous_projects", "WorkHistory"),

    # Nested paths written by earlier merges, the fact bridge or the model.
    *_aliases(ALIAS_STORED_PATH, "profile.name", "profile.full_name", "profile.profile_name"),
    *_aliases(ALIAS_STORED_PATH, "profile.designation", "profile.role", "profile.title",
              "professional_experience.role", "professional_experience.title",
              "professional_experience.designation",
              note="Only the current title; past titles belong in employment_history."),
    *_aliases(ALIAS_STORED_PATH, "profile.company", "professional_experience.company",
              note="Only the current employer."),
    *_aliases(ALIAS_STORED_PATH, "profile.department", "professional_experience.department"),
    *_aliases(ALIAS_STORED_PATH, "team_structure.team", "professional_experience.team",
              "team_structure.team_name"),
    *_aliases(ALIAS_STORED_PATH, "team_structure.manager",
              "team_structure.manager_name", "professional_experience.manager_name"),
    *_aliases(ALIAS_STORED_PATH, "team_structure.manager_role",
              "team_structure.manager_designation",
              "professional_experience.manager_designation"),
    *_aliases(ALIAS_STORED_PATH, "team_structure.skip_level_manager",
              "team_structure.skip_manager_name"),
    *_aliases(ALIAS_STORED_PATH, "professional_experience.years_of_experience",
              "professional_experience.experience_years"),
    *_aliases(ALIAS_STORED_PATH, "current_projects[].project_name", "current_projects[].name"),
    *_aliases(ALIAS_STORED_PATH, "previous_projects[].project_name", "previous_projects[].name"),
    *_aliases(ALIAS_STORED_PATH, "current_projects[].user_role", "current_projects[].role"),
    *_aliases(ALIAS_STORED_PATH, "previous_projects[].user_role", "previous_projects[].role"),

    # Flat persona-fact keys (extraction prompts, OracleDAL.PREFERRED_FACT_KEYS,
    # the fact bridge in user_summary._merge_profile_facts_into_summary).
    *_aliases(ALIAS_FACT_KEY, "profile.name", "full_name", "name", "profile_name"),
    *_aliases(ALIAS_FACT_KEY, "profile.preferred_name", "preferred_name"),
    *_aliases(ALIAS_FACT_KEY, "profile.designation", "role", "title", "designation"),
    *_aliases(ALIAS_FACT_KEY, "profile.company", "company"),
    *_aliases(ALIAS_FACT_KEY, "profile.department", "department"),
    *_aliases(ALIAS_FACT_KEY, "profile.location", "location"),
    *_aliases(ALIAS_FACT_KEY, "team_structure.team", "team", "team_name", "department_team"),
    *_aliases(ALIAS_FACT_KEY, "team_structure.manager",
              "manager", "manager_name", "reporting_manager", "boss"),
    *_aliases(ALIAS_FACT_KEY, "team_structure.manager_role",
              "manager_role", "manager_designation"),
    *_aliases(ALIAS_FACT_KEY, "team_structure.skip_level_manager", "skip_manager_name"),
    *_aliases(ALIAS_FACT_KEY, "professional_experience.years_of_experience",
              "years_of_experience", "experience_years"),
    *_aliases(ALIAS_FACT_KEY, "professional_experience.ai_experience_years",
              "ai_experience_years"),
    *_aliases(ALIAS_FACT_KEY, "professional_experience.work_style", "work_style"),
    *_aliases(ALIAS_FACT_KEY, "current_projects[].project_name",
              "project", "project_name", "current_project"),

    # Persona-fact key prefixes; the suffix is a slug of the value.
    *_aliases(ALIAS_FACT_KEY_PREFIX, "team_structure.teammates[].name", "teammate_"),
    *_aliases(ALIAS_FACT_KEY_PREFIX, "current_projects[].project_name", "project_"),
    *_aliases(ALIAS_FACT_KEY_PREFIX, "technical_skills", "skill_", "technology_", "tech_"),
    *_aliases(ALIAS_FACT_KEY_PREFIX, "professional_goals", "goal_"),
    *_aliases(ALIAS_FACT_KEY_PREFIX, "constraints", "constraint_"),
]

ALIASES: Tuple[AliasSpec, ...] = tuple(_ALIAS_LIST)
_ALIAS_INDEX: Mapping[Tuple[str, str], AliasSpec] = MappingProxyType(
    {(a.kind, a.alias): a for a in _ALIAS_LIST}
)


# --------------------------------------------------------------------------
# Overlapping meanings
# --------------------------------------------------------------------------

OVERLAP_RULES: Tuple[OverlapRule, ...] = (
    OverlapRule("current_job_title",
                ("profile.designation", "professional_experience.role",
                 "professional_experience.title", "current_projects[].user_role"),
                "profile.designation",
                "The current job title lives only in profile.designation. A role on "
                "one project is that project's user_role."),
    OverlapRule("past_job_title",
                ("professional_experience.employment_history[].title", "profile.designation"),
                "professional_experience.employment_history[].title",
                "Titles the user no longer holds go to employment_history."),
    OverlapRule("current_vs_past_employer",
                ("profile.company", "professional_experience.employment_history[].company"),
                "profile.company",
                "profile.company is the current employer; earlier employers go to "
                "employment_history."),
    OverlapRule("department_vs_team",
                ("profile.department", "team_structure.team"),
                None,
                "department is the organisational unit or function; team is the "
                "immediate group the user works in daily. Both may be set."),
    OverlapRule("direct_manager",
                ("team_structure.manager", "professional_experience.manager",
                 "team_structure.manager_role", "professional_experience.manager_role"),
                "team_structure.manager",
                "team_structure holds the manager. The professional_experience copies "
                "are kept equal to it and are never written alone."),
    OverlapRule("skill_vs_preference",
                ("technical_skills", "technical_preferences.preferred_languages",
                 "technical_preferences.preferred_frameworks",
                 "technical_preferences.preferred_databases",
                 "technical_preferences.preferred_platforms",
                 "technical_preferences.preferred_tools"),
                None,
                "'I know / have used X' is a skill. 'I prefer / choose X' is a "
                "preference; also add X to technical_skills if they have the skill."),
    OverlapRule("skill_vs_proficiency",
                ("technical_skills", "professional_experience.proficiency"),
                None,
                "technical_skills lists names only. Level or years for a skill go to "
                "proficiency, with the name also in technical_skills."),
    OverlapRule("technology_vs_domain",
                ("technical_skills", "professional_experience.domain_expertise"),
                None,
                "Technologies go to technical_skills; business or subject areas go to "
                "domain_expertise."),
    OverlapRule("total_vs_area_years",
                ("professional_experience.years_of_experience",
                 "professional_experience.proficiency[].years",
                 "professional_experience.ai_experience_years"),
                None,
                "years_of_experience is the total career. Years in one skill or area go "
                "to proficiency; ai_experience_years is kept but not written anew."),
    OverlapRule("constraint_vs_preference",
                ("constraints", "technical_preferences", "response_preferences"),
                None,
                "'Must / cannot' imposed from outside is a constraint. 'Want / prefer' "
                "chosen by the user is a preference."),
    OverlapRule("response_vs_technical_preference",
                ("response_preferences", "technical_preferences"),
                None,
                "How the assistant should answer is a response preference; choices "
                "about the user's own technical work are technical preferences."),
    OverlapRule("work_style_vs_response_preference",
                ("professional_experience.work_style", "response_preferences"),
                None,
                "work_style is how the user works with others; response_preferences "
                "is how the assistant should reply."),
    OverlapRule("project_vs_goal",
                ("current_projects", "professional_goals"),
                None,
                "A concrete piece of work is a project; a desired future outcome is "
                "a goal."),
    OverlapRule("interest_vs_goal",
                ("profile.professional_interests", "professional_goals"),
                None,
                "A topic the user follows is an interest; something they are working "
                "towards is a goal."),
    OverlapRule("current_vs_previous_project",
                ("current_projects", "previous_projects"),
                None,
                "A project moves from current_projects to previous_projects when the "
                "user says it ended, keeping its fields."),
    OverlapRule("project_technologies_vs_skills",
                ("current_projects[].technologies", "previous_projects[].technologies",
                 "technical_skills"),
                None,
                "Technologies used on a project stay on the project; add them to "
                "technical_skills only when the user claims the skill."),
    OverlapRule("legacy_free_text",
                ("profile.general_profile", "technical_preferences.general",
                 "response_preferences.general"),
                None,
                "Legacy free text is kept as written and never split; new facts go to "
                "the specific fields or notes."),
    OverlapRule("notes_vs_additional_information",
                ("profile.notes", "technical_preferences.notes",
                 "response_preferences.notes", "professional_experience.notes",
                 "team_structure.notes", "current_projects[].notes",
                 "previous_projects[].notes", FALLBACK_SECTION),
                None,
                "A fact about a known section or project goes to that notes list; "
                "additional_information is only for facts that belong to no section."),
)


# --------------------------------------------------------------------------
# Fallback
# --------------------------------------------------------------------------

FALLBACK_STEPS: Tuple[Tuple[str, str], ...] = (
    ("authoritative_field",
     "If a registered field matches the meaning, write it there."),
    ("alias",
     "If the information matches a legacy key or alias, write new values to "
     "the registered path it means."),
    ("section_notes",
     "If the fact is about a known section or project but no field fits, add it "
     "to that section's notes (a project's own notes for project facts)."),
    ("additional_information",
     "If the fact is relevant professional information that belongs to no "
     "section, add it to additional_information."),
    ("exclude",
     "If the fact is not professional, not durable, or matches an exclusion "
     "rule, do not store it."),
)

FALLBACK_RULES: Tuple[str, ...] = (
    "Never invent a key: every written path is registered, or a notes or "
    "additional_information item.",
    "Keep the user's uncertainty: 'considering moving to Berlin' is a note, not "
    "a location.",
    "One statement per item; no paragraphs.",
    "Keys already stored outside the registered paths stay exactly as they are; "
    "never add new ones.",
)

# For maintainers of this registry; not rendered into prompts.
REGISTRY_MAINTENANCE_RULES: Tuple[str, ...] = (
    "A recurring kind of note can be promoted to a registered field by adding the "
    "field and listing the old pattern as its alias. Stored data is never migrated.",
)


def notes_path_for(section: str) -> Optional[str]:
    """Notes list for a section, or None when the section has none."""
    spec = SECTIONS.get(section)
    return spec.notes_path if spec else None


def fallback_path(section: Optional[str] = None) -> str:
    """Where a relevant fact goes when no registered field fits.

    The section's notes when it has one, otherwise additional_information.
    For project sections the returned path is the notes of the project item
    the fact is about.
    """
    if section:
        notes = notes_path_for(section)
        if notes:
            return notes
    return FALLBACK_SECTION


# --------------------------------------------------------------------------
# Exclusions
# --------------------------------------------------------------------------

EXCLUSION_RULES: Tuple[ExclusionRule, ...] = (
    ExclusionRule(
        "contact_details",
        "Email addresses, phone numbers, postal addresses and other contact "
        "channels, of the user or of anyone else (manager, teammates, HR, clients).",
        tokens=("email", "e_mail", "email_id", "mail_id", "phone", "phone_number",
                "telephone", "mobile_number", "mobile_no", "whatsapp", "fax",
                "contact", "home_address", "postal_address", "residential_address",
                "mailing_address", "street_address", "pincode", "pin_code",
                "zip_code", "postcode", "linkedin", "twitter", "skype"),
        exact_keys=("address", "mobile"),
        examples=("email", "personal_email", "phone", "mobile_number", "home_address",
                  "manager_email", "teammate_priya_phone", "hr_contact", "address"),
    ),
    ExclusionRule(
        "personal_identifiers",
        "Date of birth, age and government or official identity numbers.",
        tokens=("date_of_birth", "dob", "birth_date", "birthday", "age", "aadhaar",
                "aadhar", "pan", "pan_number", "passport", "ssn", "national_id",
                "voter_id", "driving_licence", "driving_license"),
        exact_keys=(),
        examples=("date_of_birth", "dob", "age", "aadhaar_number", "pan", "passport_number"),
    ),
    ExclusionRule(
        "credentials",
        "Passwords, one-time codes, PINs, keys and access tokens.",
        tokens=("password", "passcode", "otp", "pin", "api_key", "secret_key",
                "client_secret", "access_token", "auth_token", "api_token",
                "bearer_token", "access_key", "private_key"),
        exact_keys=("secret", "token"),
        examples=("password", "otp", "api_key", "access_token"),
    ),
    ExclusionRule(
        "personal_life",
        "Family, relationships, health, religion and similar personal matters.",
        tokens=("marital_status", "spouse", "wife", "husband", "children", "kids",
                "family_members", "religion", "caste", "health_condition", "medical",
                "disability", "sexual_orientation"),
        exact_keys=("family", "health"),
        examples=("marital_status", "spouse_name", "religion", "medical_history"),
    ),
)


def normalize_key(key: str) -> str:
    """Lower-case snake_case form of a key, as the fact store normalises keys."""
    return re.sub(r"[^a-z0-9]+", "_", str(key).casefold()).strip("_")


def excluded_rule_for(key: str) -> Optional[str]:
    """Id of the exclusion rule a key matches, or None."""
    normalized = normalize_key(key)
    if not normalized:
        return None
    padded = f"_{normalized}_"
    for rule in EXCLUSION_RULES:
        if normalized in rule.exact_keys:
            return rule.id
        if any(f"_{token}_" in padded for token in rule.tokens):
            return rule.id
    return None


def is_excluded_key(key: str) -> bool:
    return excluded_rule_for(key) is not None


# Value patterns for excluded information that can hide inside an allowed
# field (a note holding an email address, a name holding a phone number).
# Checked in order; the first match wins.
_EXCLUDED_VALUE_PATTERNS: Tuple[Tuple[str, "re.Pattern[str]"], ...] = (
    ("personal_identifiers", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),          # PAN
    ("personal_identifiers", re.compile(r"(?<!\d)\d{4}[ -]?\d{4}[ -]?\d{4}(?!\d)")),  # Aadhaar
    ("contact_details", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("contact_details", re.compile(r"\blinkedin\.com/", re.IGNORECASE)),
)
_PHONE_CANDIDATE = re.compile(r"\+?\d[\d ().-]{6,}\d")
_PHONE_MIN_DIGITS = 10


def excluded_rule_for_value(value: Any) -> Optional[str]:
    """Id of the exclusion rule a text value matches, or None.

    Detects email addresses, profile URLs, phone numbers (a run of 10 or more
    digits with optional separators), PAN and Aadhaar numbers. Dates, years
    and ordinary figures do not match.
    """
    if not isinstance(value, str):
        return None
    for rule_id, pattern in _EXCLUDED_VALUE_PATTERNS:
        if pattern.search(value):
            return rule_id
    for candidate in _PHONE_CANDIDATE.findall(value):
        if sum(char.isdigit() for char in candidate) >= _PHONE_MIN_DIGITS:
            return "contact_details"
    return None


# --------------------------------------------------------------------------
# Lookups
# --------------------------------------------------------------------------

def get_field(path: str) -> Optional[FieldSpec]:
    return FIELDS.get(path)


def iter_fields(section: Optional[str] = None) -> Iterator[FieldSpec]:
    for spec in _FIELD_LIST:
        if section is None or spec.section == section:
            yield spec


def persona_category_for(path: str) -> str:
    """Persona-fact category the flatteners give a value stored at ``path``."""
    section = SECTIONS.get(_strip_brackets(path.split(".", 1)[0]))
    return section.persona_category if section else CAT_OTHER


def resolve_alias(alias: str, kind: Optional[str] = None) -> Optional[str]:
    """Authoritative path for an alias, or None.

    Without ``kind`` the kinds are tried in ALIAS_KINDS order. Prefix aliases
    match a fact key that starts with the prefix and has a non-empty suffix;
    exact fact keys win over prefixes.
    """
    kinds = (kind,) if kind else ALIAS_KINDS
    for current in kinds:
        if current == ALIAS_FACT_KEY_PREFIX:
            key = normalize_key(alias)
            for spec in _ALIAS_LIST:
                if (spec.kind == ALIAS_FACT_KEY_PREFIX and key.startswith(spec.alias)
                        and len(key) > len(spec.alias)):
                    return spec.target
            continue
        lookup = normalize_key(alias) if current == ALIAS_FACT_KEY else alias
        spec = _ALIAS_INDEX.get((current, lookup))
        if spec:
            return spec.target
    return None


def resolve_path(path: str) -> Optional[str]:
    """Authoritative path for a stored path: itself, or its alias target."""
    if path in FIELDS:
        return path
    return resolve_alias(path, ALIAS_STORED_PATH) or resolve_alias(path, ALIAS_LEGACY_TOP_LEVEL)


def aliases_for(path: str) -> Tuple[AliasSpec, ...]:
    return tuple(a for a in _ALIAS_LIST if a.target == path)


def overlaps_for(path: str) -> Tuple[OverlapRule, ...]:
    return tuple(rule for rule in OVERLAP_RULES if path in rule.paths)


def field_contract(path: str) -> Dict[str, Any]:
    """Everything the registry says about one field, as plain data."""
    spec = FIELDS[path]
    return {
        "path": spec.path,
        "section": spec.section,
        "description": spec.description,
        "types": list(spec.types),
        "item_types": list(spec.item_types),
        "legacy_item_types": list(spec.legacy_item_types),
        "status": spec.status,
        "identity": spec.identity,
        "mirror_of": spec.mirror_of,
        "prefer": spec.prefer,
        "model_writable": spec.model_writable,
        "suggested_values": list(spec.suggested_values),
        "format_hint": spec.format_hint,
        "examples": deepcopy(list(spec.examples)),
        "persona_category": persona_category_for(spec.path),
        "aliases": [{"alias": a.alias, "kind": a.kind} for a in aliases_for(spec.path)],
        "overlaps": [rule.id for rule in overlaps_for(spec.path)],
        "fallback": fallback_path(spec.section),
    }


# --------------------------------------------------------------------------
# Values
# --------------------------------------------------------------------------

def json_type(value: Any) -> Optional[str]:
    if isinstance(value, bool):
        return BOOLEAN
    if isinstance(value, (int, float)):
        return NUMBER
    if isinstance(value, str):
        return STRING
    if isinstance(value, dict):
        return OBJECT
    if isinstance(value, list):
        return ARRAY
    return None


def value_matches(spec: FieldSpec, value: Any, *, allow_legacy: bool = True) -> bool:
    """True when ``value`` has a type the field accepts.

    Legacy item types (plain-string project items) count only when
    ``allow_legacy`` is true; writers should check with allow_legacy=False.
    """
    value_type = json_type(value)
    if value_type not in spec.types:
        return False
    if value_type == ARRAY and spec.item_types:
        allowed = spec.item_types + (spec.legacy_item_types if allow_legacy else ())
        return all(json_type(item) in allowed for item in value)
    return True


def _assign(document: Dict[str, Any], path: str, value: Any) -> None:
    node: Dict[str, Any] = document
    tokens = path.split(".")
    for token in tokens[:-1]:
        if token.endswith("[]"):
            items = node.setdefault(token[:-2], [])
            if not items:
                items.append({})
            node = items[0]
        else:
            node = node.setdefault(token, {})
    node[tokens[-1]] = value


def build_example_summary() -> Dict[str, Any]:
    """A summary filled from every field's first example, in section order."""
    document: Dict[str, Any] = {}
    for spec in _FIELD_LIST:
        if spec.path in CHILDREN:
            continue  # built from its children
        _assign(document, spec.path, deepcopy(spec.examples[0]))
    return {name: document[name] for name in SECTION_ORDER if name in document}


# --------------------------------------------------------------------------
# Audit of stored summaries (read-only)
# --------------------------------------------------------------------------

def _classify(registry_path: str) -> Tuple[str, Optional[str], Optional[str]]:
    if registry_path in FIELDS:
        return AUDIT_AUTHORITATIVE, registry_path, None
    target = resolve_alias(registry_path, ALIAS_STORED_PATH)
    if target:
        return AUDIT_ALIAS, target, None
    for token in registry_path.split("."):
        rule = excluded_rule_for(_strip_brackets(token))
        if rule:
            return AUDIT_EXCLUDED, None, rule
    return AUDIT_UNREGISTERED, None, None


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _is_scalar_list(value: Any) -> bool:
    return isinstance(value, list) and all(not isinstance(i, (dict, list)) for i in value)


def audit_summary(summary: Mapping[str, Any]) -> List[PathAudit]:
    """Classify every non-empty stored leaf of a summary. Never mutates it.

    Scalars and lists of scalars are leaves. A plain-string item of a project
    section is reported as an alias of that item's project_name. Every status
    is preserved as stored (see PRESERVE_EXISTING_VALUES).
    """
    results: List[PathAudit] = []

    def leaf(concrete: str, registry_path: str) -> None:
        status, target, rule = _classify(registry_path)
        results.append(PathAudit(concrete, registry_path, status, target, rule))

    def walk(value: Any, concrete: str, registry_path: str) -> None:
        if _is_empty(value):
            return
        if isinstance(value, dict):
            for key, nested in value.items():
                walk(nested, f"{concrete}.{key}", f"{registry_path}.{key}")
            return
        if isinstance(value, list):
            if _is_scalar_list(value) and registry_path not in PROJECT_SECTIONS:
                leaf(concrete, registry_path)
                return
            for index, item in enumerate(value):
                item_concrete = f"{concrete}[{index}]"
                item_registry = f"{registry_path}[]"
                if isinstance(item, (dict, list)):
                    walk(item, item_concrete, item_registry)
                elif not _is_empty(item):
                    if registry_path in PROJECT_SECTIONS:
                        results.append(PathAudit(
                            item_concrete, item_registry, AUDIT_ALIAS,
                            f"{registry_path}[].project_name",
                        ))
                    else:
                        leaf(item_concrete, item_registry)
            return
        leaf(concrete, registry_path)

    for key, value in summary.items():
        key = str(key)
        legacy_target = resolve_alias(key, ALIAS_LEGACY_TOP_LEVEL)
        if legacy_target and not _is_empty(value):
            results.append(PathAudit(key, key, AUDIT_ALIAS, legacy_target))
            continue
        walk(value, key, key)
    return results


# --------------------------------------------------------------------------
# Prompt rendering
# --------------------------------------------------------------------------
# Compact text generated from the registry for the summary-merge prompt in
# user_summary.py. Everything below is derived from the specs above, so the
# prompt changes only when the registry does.

FORMAT_TAGS: Mapping[str, str] = MappingProxyType({
    DATE_FORMAT_HINT: "date",
    AMOUNT_FORMAT_HINT: "amount",
    NOTE_FORMAT_HINT: "statements",
})


def _compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def type_label(spec: FieldSpec) -> str:
    """Compact type, e.g. "string", "number|string", "array<object>"."""
    labels = []
    for value_type in spec.types:
        if value_type == ARRAY and spec.item_types:
            labels.append(f"array<{'|'.join(spec.item_types)}>")
        else:
            labels.append(value_type)
    return "|".join(labels)


def render_structure_json() -> str:
    """Top-level skeleton, in the compact form the merge prompt always used."""
    return _compact_json({
        name: ({} if SECTIONS[name].container == OBJECT else [])
        for name in SECTION_ORDER
    })


def render_field_line(spec: FieldSpec) -> str:
    """One compact definition line for a registered path."""
    tags: List[str] = []
    if spec.status == LEGACY:
        tags.append(f"legacy: keep as is; write new information to {spec.prefer}")
    if spec.suggested_values:
        tags.append("usual values: " + ", ".join(spec.suggested_values))
    if spec.format_hint:
        tags.append(f"format: {FORMAT_TAGS[spec.format_hint]}")
    if spec.path in SECTIONS and fallback_path(spec.path) != spec.path:
        tags.append(f"fallback: {fallback_path(spec.path)}")
    if spec.path not in CHILDREN and spec.model_writable:
        tags.append("e.g. " + _compact_json(spec.examples[0]))
    indent = "  " * spec.path.count(".")
    line = f"{indent}- {spec.path} ({type_label(spec)}): {spec.description}"
    return line + (f" [{'; '.join(tags)}]" if tags else "")


def render_field_definitions() -> str:
    return "\n".join(render_field_line(spec) for spec in _FIELD_LIST)


def render_format_legend() -> str:
    return "\n".join(f"- {tag}: {hint}" for hint, tag in FORMAT_TAGS.items())


def render_overlap_rules() -> str:
    return "\n".join(f"- {rule.guidance}" for rule in OVERLAP_RULES)


def render_fallback_rules() -> str:
    steps = [f"{index}. {text}" for index, (_, text) in enumerate(FALLBACK_STEPS, 1)]
    rules = [f"- {text}" for text in FALLBACK_RULES]
    return "\n".join(steps + rules)


def render_exclusion_rules() -> str:
    return "\n".join(f"- {rule.description}" for rule in EXCLUSION_RULES)


def render_legacy_aliases() -> str:
    """Stored legacy paths grouped by the registered path they mean."""
    grouped: Dict[str, List[str]] = {}
    for alias in _ALIAS_LIST:
        if alias.kind == ALIAS_STORED_PATH:
            grouped.setdefault(alias.target, []).append(alias.alias)
    return "\n".join(
        f"- {', '.join(aliases)} = {target}" for target, aliases in grouped.items()
    )


__all__ = [
    "ALIASES", "ALIAS_FACT_KEY", "ALIAS_FACT_KEY_PREFIX", "ALIAS_KINDS",
    "ALIAS_LEGACY_TOP_LEVEL", "ALIAS_STORED_PATH", "AUDIT_ALIAS",
    "AUDIT_AUTHORITATIVE", "AUDIT_EXCLUDED", "AUDIT_UNREGISTERED", "AliasSpec",
    "CHILDREN", "CORE_SECTION_ORDER", "EXCLUSION_RULES", "ExclusionRule",
    "FALLBACK_RULES", "FALLBACK_SECTION", "FALLBACK_STEPS", "FIELDS", "FieldSpec",
    "NOTES_KEY", "OVERLAP_RULES", "OverlapRule", "PRESERVE_EXISTING_VALUES",
    "PROJECT_SECTIONS", "PathAudit", "REGISTRY_MAINTENANCE_RULES",
    "REGISTRY_VERSION", "RESERVED_KEY_PATHS",
    "RESERVED_KEY_SCOPE", "RESERVED_MANAGER_KEYS", "SECTIONS", "SECTION_ORDER",
    "SectionSpec", "aliases_for", "audit_summary", "build_example_summary",
    "excluded_rule_for", "excluded_rule_for_value", "fallback_path",
    "field_contract", "get_field",
    "is_excluded_key", "iter_fields", "json_type", "normalize_key",
    "notes_path_for", "overlaps_for", "persona_category_for", "resolve_alias",
    "resolve_path", "value_matches",
    "FORMAT_TAGS", "render_exclusion_rules", "render_fallback_rules",
    "render_field_definitions", "render_field_line", "render_format_legend",
    "render_legacy_aliases", "render_overlap_rules", "render_structure_json",
    "type_label",
]

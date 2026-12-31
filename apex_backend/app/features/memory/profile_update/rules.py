"""How checked facts are saved: the code picks fill, replace, add or remove.

apply_facts() is pure. The caller runs it inside the Redis transaction, on the
newest profile, so it may run more than once. Each fact is applied on its own
through summary_updates, which validates types and exclusions and keeps the
manager copy and legacy keys in step; a fact that cannot be applied never
stops the others.

  single value   empty: fill. Same: nothing. Different: replace.
  list           add what is missing; "not X but Y" swaps; withdrawals remove.
  records        update the matching record, otherwise add one.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from app.features.memory.profile_update import facts as f
from app.features.memory.summaries import summary_registry as reg
from app.features.memory.summaries import summary_updates as updates

# Outcome codes, safe to log.
FILLED = "filled"
REPLACED = "replaced"
ADDED = "added"
REMOVED = "removed"
MOVED = "moved"
UNCHANGED = "unchanged"
KEPT_FULLER = "kept_fuller_name"
KEPT_STORED = "kept_stored_value"   # not proven enough to overwrite
NOT_STORED = "nothing_to_withdraw"
AMBIGUOUS = "ambiguous_record"
FAILED = "rejected"
CLEARED = "cleared_with_old_job"
ARCHIVED = "archived_old_job"

COMPANY = "profile.company"
DESIGNATION = "profile.designation"
MANAGER = "team_structure.manager"
MANAGER_ROLE = "team_structure.manager_role"
HISTORY = "professional_experience.employment_history"
EXPERIENCE_NOTES = "professional_experience.notes"
CURRENT, PREVIOUS = reg.PROJECT_SECTIONS
_OPEN_STATUSES = frozenset({"active", "planned", "on_hold", "on hold", "in progress", "ongoing"})

# Details of a job that end with it.
_JOB_FIELDS = (
    DESIGNATION, "profile.department", "team_structure.team", "team_structure.team_size",
    MANAGER, MANAGER_ROLE, "team_structure.skip_level_manager",
)


@dataclass
class Outcome:
    path: str
    code: str
    detail: str = ""  # an error code of summary_updates; never a value


@dataclass
class ApplyResult:
    profile: Dict[str, Any]
    changed: bool
    outcomes: List[Outcome] = field(default_factory=list)
    withdrew: bool = False


class _Failed(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


class _Draft:
    """The profile being changed."""

    def __init__(self, profile: Dict[str, Any]) -> None:
        self.profile = profile

    def run(self, *operations: Dict[str, Any]) -> bool:
        """Apply operations together or not at all; True when something changed."""
        if not operations:
            return False
        result = updates.apply_profile_update(self.profile, {"operations": list(operations)})
        if not result.accepted:
            raise _Failed(FAILED, result.errors[0].code)
        self.profile = result.summary
        return result.changed

    def value(self, path: str) -> Any:
        """The stored value, also when only a copy or a legacy key holds it."""
        parent, key = path.rsplit(".", 1) if "." in path else (None, path)
        node = self.profile.get(parent) if parent else self.profile
        current = node.get(key) if isinstance(node, dict) else None
        if current not in (None, "", [], {}):
            return current
        copy = updates._alias_value(self.profile, path)
        return None if copy is updates._MISSING else copy

    def items(self, section: str) -> List[Any]:
        parent, key = section.rsplit(".", 1) if "." in section else (None, section)
        node = self.profile.get(parent) if parent else self.profile
        items = node.get(key) if isinstance(node, dict) else None
        return items if isinstance(items, list) else []


def apply_facts(profile: Mapping[str, Any], facts: Sequence[f.Fact]) -> ApplyResult:
    """Save ``facts`` to a copy of ``profile``."""
    draft = _Draft(deepcopy(dict(profile)))
    outcomes: List[Outcome] = []
    withdrew = False
    ordered = _in_order(facts)
    given = {fact.path for fact in ordered if fact.intent != f.WITHDRAW}
    for fact in ordered:
        before = draft.profile
        try:
            done = _apply(draft, fact, given)
        except _Failed as exc:
            draft.profile = before
            done = [Outcome(fact.path, exc.code, exc.detail)]
        outcomes += done
        withdrew |= any(o.code == REMOVED for o in done)
    return ApplyResult(draft.profile, draft.profile != dict(profile), outcomes, withdrew)


def _in_order(facts: Sequence[f.Fact]) -> List[f.Fact]:
    """Company first (it may clear other fields), then withdrawals, then the rest."""
    named_company = any(x.path == COMPANY and x.intent != f.WITHDRAW for x in facts)
    left_company = any(x.path == COMPANY and x.intent == f.WITHDRAW for x in facts)
    kept = []
    for fact in facts:
        if fact.path == COMPANY and named_company:
            if fact.intent == f.WITHDRAW:
                continue  # "I left NSE and joined TCS" is one change
            if left_company and fact.intent != f.CORRECTION:
                fact = replace(fact, new_job=True)
        kept.append(fact)

    def rank(fact: f.Fact) -> int:
        if fact.path == COMPANY:
            return 0
        return 1 if fact.intent == f.WITHDRAW else 2

    return sorted(kept, key=rank)


def _apply(draft: _Draft, fact: f.Fact, given: set) -> List[Outcome]:
    if fact.item is not None:
        return _withdraw_record_field(draft, fact)
    if f.is_record_list(fact.path):
        if fact.intent == f.WITHDRAW:
            return _withdraw_record(draft, fact)
        return _save_record(draft, fact)
    if reg.ARRAY in reg.FIELDS[fact.path].types:
        return _save_list(draft, fact)
    return _save_single(draft, fact, given)


# ---------------------------------------------------------------------------
# Single values
# ---------------------------------------------------------------------------

def _acronym(text: Any) -> str:
    words = f.content_tokens(text)
    return "".join(w[0] for w in words) if len(words) > 1 else ""


def _same_thing(new: Any, stored: Any) -> bool:
    """Another way to write the stored name: "NSE India", "National Stock Exchange"."""
    a, b = set(f.tokens(new)), set(f.tokens(stored))
    if not a or not b:
        return False
    flat_new, flat_stored = "".join(f.tokens(new)), "".join(f.tokens(stored))
    return (a <= b or b <= a or f.similar_spelling(new, stored)
            or _acronym(new) == flat_stored or _acronym(stored) == flat_new)


def _save_single(draft: _Draft, fact: f.Fact, given: set) -> List[Outcome]:
    path, new = fact.path, fact.value
    stored = draft.value(path)

    if fact.intent == f.WITHDRAW:
        if stored is None:
            return [Outcome(path, NOT_STORED)]
        if new is not None and not _same_thing(new, stored):
            return [Outcome(path, NOT_STORED)]  # "Parag left" after Pranjali was saved
        if path == COMPANY:
            done = _leave_job(draft, given)
            draft.run({"op": "remove", "path": path})
            return done + [Outcome(path, REMOVED)]
        draft.run({"op": "remove", "path": path})
        done = [Outcome(path, REMOVED)]
        if path == MANAGER and MANAGER_ROLE not in given and draft.value(MANAGER_ROLE):
            draft.run({"op": "remove", "path": MANAGER_ROLE})
            done.append(Outcome(MANAGER_ROLE, REMOVED))
        return done

    if stored is None:
        draft.run({"op": "add", "path": path, "value": new})
        return [Outcome(path, FILLED)]
    if updates._same(stored, new) or str(stored).casefold() == str(new).casefold():
        if fact.intent == f.CORRECTION and stored != new:
            draft.run({"op": "set", "path": path, "value": new})  # spelling of the case
            return [Outcome(path, REPLACED)]
        return [Outcome(path, UNCHANGED)]
    if path in f.PERSON_FIELDS and fact.intent == f.STATE and f.is_shorter_form(new, stored):
        return [Outcome(path, KEPT_FULLER)]
    if not fact.can_replace:
        return [Outcome(path, KEPT_STORED)]

    done = []
    if path == COMPANY and fact.new_job and not _same_thing(new, stored):
        done = _leave_job(draft, given)
    draft.run({"op": "set", "path": path, "value": new})
    done.append(Outcome(path, REPLACED))
    if (path == MANAGER and MANAGER_ROLE not in given and draft.value(MANAGER_ROLE)
            and not _same_thing(new, stored)):
        draft.run({"op": "remove", "path": MANAGER_ROLE})
        done.append(Outcome(MANAGER_ROLE, REMOVED))
    return done


def _leave_job(draft: _Draft, given: set) -> List[Outcome]:
    """Keep the old company and title as history; clear what belonged to the job."""
    company, title = draft.value(COMPANY), draft.value(DESIGNATION)
    try:
        if title:
            draft.run({"op": "add", "path": HISTORY,
                       "value": {"company": str(company), "title": str(title)}})
            done = [Outcome(HISTORY, ARCHIVED)]
        else:  # a history record needs a title
            draft.run({"op": "add", "path": EXPERIENCE_NOTES,
                       "value": f"Previously worked at {company}"})
            done = [Outcome(EXPERIENCE_NOTES, ARCHIVED)]
    except _Failed as exc:
        # Without the history nothing may be cleared: it could not be recovered.
        raise _Failed(FAILED, exc.detail) from exc
    for path in _JOB_FIELDS:
        if path not in given and draft.value(path) is not None:
            draft.run({"op": "remove", "path": path})
            done.append(Outcome(path, CLEARED))
    return done


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------

def _find_text(items: Sequence[Any], wanted: str) -> Optional[str]:
    """The stored item meant by ``wanted``: the same text, else one clear match."""
    texts = [i for i in items if isinstance(i, str)]
    for text in texts:
        if f.tokens(text) == f.tokens(wanted):
            return text
    words = set(f.content_tokens(wanted))
    if len(words) < 2:
        return None
    close = [t for t in texts
             if len(words & set(f.content_tokens(t))) / len(words | set(f.content_tokens(t))) >= 0.6]
    return close[0] if len(close) == 1 else None


def _already_said(items: Sequence[Any], text: str, statements: bool) -> bool:
    words = f.tokens(text)
    for item in items:
        if not isinstance(item, str):
            continue
        if f.tokens(item) == words:
            return True
        if (statements and len(words) > 2 and f.same_polarity(item, text)
                and set(f.content_tokens(text)) <= set(f.content_tokens(item))):
            return True
    return False


def _save_list(draft: _Draft, fact: f.Fact) -> List[Outcome]:
    path = fact.path
    statements = path in f.STATEMENT_LISTS
    stored = draft.value(path)
    if stored is not None and not isinstance(stored, list):
        raise _Failed(FAILED, updates.E_STORED_TYPE)
    items = stored or []

    if fact.intent == f.WITHDRAW:
        if fact.value is None:
            # Never empty a whole list on a general remark.
            return [Outcome(path, NOT_STORED)]
        gone = [m for m in (_find_text(items, v) for v in fact.value) if m is not None]
        if not gone:
            return [Outcome(path, NOT_STORED)]
        draft.run({"op": "remove", "path": path, "value": gone})
        return [Outcome(path, REMOVED)]

    done = []
    if fact.old_value and fact.intent in (f.CORRECTION, f.CHANGE):
        old = _find_text(items, fact.old_value)
        swap = fact.intent == f.CORRECTION or statements
        if swap and old is not None and not any(f.tokens(old) == f.tokens(v) for v in fact.value):
            draft.run({"op": "remove", "path": path, "value": [old]})
            items = [i for i in items if i != old]
            done.append(Outcome(path, REPLACED))
    new = [v for v in fact.value if not _already_said(items, v, statements)]
    if new:
        draft.run({"op": "add", "path": path, "value": new})
        if not done:
            done.append(Outcome(path, ADDED))
    return done or [Outcome(path, UNCHANGED)]


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

_GENERIC = frozenset("project app application system platform tool the a an".split())


def _name_key(name: Any) -> str:
    words = f.tokens(name)
    return "".join([w for w in words if w not in _GENERIC] or words)


def _identity(item: Any, section: str) -> Optional[Dict[str, Any]]:
    values = {}
    for name in f.identity_fields(section):
        value = updates._identity_value(item, section, name)
        if value is updates._MISSING:
            return None
        values[name] = value
    return values


def _find_record(draft: _Draft, section: str, wanted: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Stored identity of the record meant by ``wanted``, or None when it is new."""
    fields = f.identity_fields(section)
    stored = [i for i in (_identity(x, section) for x in draft.items(section)) if i]
    given = {k: wanted[k] for k in fields if k in wanted}
    if not given:
        return None

    def matching(test: Any) -> List[Dict[str, Any]]:
        return [s for s in stored if all(test(given[k], s[k]) for k in given)]

    exact = matching(updates._same)
    if len(exact) > 1:
        raise _Failed(AMBIGUOUS)
    if exact:
        return exact[0]
    if section in reg.PROJECT_SECTIONS or section in f.PEOPLE_LISTS:
        same = matching(lambda a, b: _name_key(a) == _name_key(b))
        if len(same) > 1:
            raise _Failed(AMBIGUOUS)
        if same:
            return same[0]
        # "Apex" for "APEX GPT", only when one record fits.
        shorter = matching(f.is_shorter_form)
        if len(shorter) == 1:
            return shorter[0]
        if len(shorter) > 1:
            raise _Failed(AMBIGUOUS)
        if section in f.PEOPLE_LISTS:
            longer = matching(lambda a, b: f.is_shorter_form(b, a))
            if len(longer) == 1:
                return longer[0]
    elif len(given) < len(fields):
        partial = matching(updates._same)
        return partial[0] if len(partial) == 1 else None
    return None


def _field_operations(section: str, match: Dict[str, Any], values: Mapping[str, Any]) -> List[Dict[str, Any]]:
    operations = []
    for key, value in values.items():
        path = f"{section}[].{key}"
        is_list = reg.ARRAY in reg.FIELDS[path].types
        operations.append({"op": "add" if is_list else "set", "path": path,
                           "match": match, "value": value})
    return operations


def _save_record(draft: _Draft, fact: f.Fact) -> List[Outcome]:
    section, value = fact.path, dict(fact.value)
    identity = f.identity_fields(section)
    found = _find_record(draft, section, value)
    moved = False

    if section in reg.PROJECT_SECTIONS:
        other = PREVIOUS if section == CURRENT else CURRENT
        in_other = _find_record(draft, other, value)
        if fact.source == f.EXTRACTED and (found or in_other):
            return [Outcome(section, UNCHANGED)]  # it cannot tell current from finished
        if in_other and found:
            draft.run({"op": "remove", "path": other, "match": in_other})
            moved = True
        elif in_other:
            draft.run({"op": "move", "path": other, "match": in_other, "to": section})
            found, moved = in_other, True
        if in_other:
            _drop_stale_status(draft, section, found, value)

    if fact.old_value and fact.intent in (f.CORRECTION, f.CHANGE) and len(identity) == 1:
        # "The project is called Nova, not Apex": rename the stored record.
        old = _find_record(draft, section, {identity[0]: fact.old_value})
        if old and found is None and identity[0] in value:
            draft.run({"op": "set", "path": f"{section}[].{identity[0]}",
                       "match": old, "value": value[identity[0]]})
            found, moved = {identity[0]: value[identity[0]]}, True

    if found is None:
        missing = [key for key in identity if key not in value]
        if missing:
            raise _Failed(FAILED, updates.E_MISSING_IDENTITY)
        draft.run({"op": "add", "path": section, "value": value})
        return [Outcome(section, ADDED)]

    details = {k: v for k, v in value.items() if k not in identity}
    operations = _field_operations(section, found, details)
    name = identity[0]
    if (section in f.PEOPLE_LISTS and name in value
            and f.is_shorter_form(found[name], value[name])):
        operations.append({"op": "set", "path": f"{section}[].{name}",
                           "match": found, "value": value[name]})  # the full name
    changed = draft.run(*operations)
    return [Outcome(section, MOVED if moved else REPLACED if changed else UNCHANGED)]


def _drop_stale_status(draft: _Draft, section: str, match: Dict[str, Any],
                       value: Mapping[str, Any]) -> None:
    """A finished project is not "active", a resumed one has no end date."""
    item = next((i for i in draft.items(section)
                 if isinstance(i, dict) and _identity(i, section) == match), None)
    if item is None:
        return
    status = str(item.get("status") or "").casefold()
    is_open = status in _OPEN_STATUSES
    stale = []
    if status and "status" not in value and is_open == (section == PREVIOUS):
        stale.append("status")
    if section == CURRENT and item.get("end_date") and "end_date" not in value:
        stale.append("end_date")
    draft.run(*({"op": "remove", "path": f"{section}[].{key}", "match": match} for key in stale))


def _withdraw_record(draft: _Draft, fact: f.Fact) -> List[Outcome]:
    section = fact.path
    found = _find_record(draft, section, fact.value)
    if found is None:
        return [Outcome(section, NOT_STORED)]
    if section == CURRENT and not fact.erase:
        # "I no longer work on Apex": it was the user's project, so keep it.
        if _find_record(draft, PREVIOUS, fact.value) is None:
            draft.run({"op": "move", "path": CURRENT, "match": found, "to": PREVIOUS})
            _drop_stale_status(draft, PREVIOUS, found, {})
            return [Outcome(section, MOVED)]
    draft.run({"op": "remove", "path": section, "match": found})
    return [Outcome(section, REMOVED)]


def _withdraw_record_field(draft: _Draft, fact: f.Fact) -> List[Outcome]:
    section = fact.path.rsplit("[].", 1)[0]
    if reg.FIELDS[fact.path].identity:
        raise _Failed(FAILED, updates.E_IDENTITY_FIELD)
    found = _find_record(draft, section, fact.item or {})
    if found is None:
        return [Outcome(fact.path, NOT_STORED)]
    changed = draft.run({"op": "remove", "path": fact.path, "match": found})
    return [Outcome(fact.path, REMOVED if changed else NOT_STORED)]


# ---------------------------------------------------------------------------
# Two sources
# ---------------------------------------------------------------------------

def _names(fact: f.Fact) -> List[str]:
    if isinstance(fact.value, dict):
        values = [fact.value.get(k) for k in f.identity_fields(fact.path)]
    elif isinstance(fact.value, list):
        values = list(fact.value)
    else:
        values = [fact.value]
    if fact.item:
        values += list(fact.item.values())
    return [str(v) for v in values + [fact.old_value] if v not in (None, "")]


def combine(model: Sequence[f.Fact], extracted: Sequence[f.Fact]) -> List[f.Fact]:
    """The model's facts, plus extracted ones about something it did not report.

    The model's reading wins: it knows corrections and withdrawals, and the
    extraction would, for example, add a withdrawn skill again.
    """
    combined = list(model)
    for fact in extracted:
        section = fact.path if fact.path not in reg.PROJECT_SECTIONS else CURRENT
        covered = False
        for other in model:
            other_section = other.path.split("[]", 1)[0]
            if other_section in reg.PROJECT_SECTIONS:
                other_section = CURRENT
            if other_section != section:
                continue
            if reg.ARRAY not in reg.FIELDS[fact.path].types:
                # "Parag left, Pranjali took over": the withdrawal of one name
                # says nothing against the other.
                covered = not (other.intent == f.WITHDRAW and other.value
                               and not _same_thing(fact.value, other.value))
            else:
                mine = {_name_key(n) for n in _names(fact)}
                covered = bool(mine & {_name_key(n) for n in _names(other)})
            if covered:
                break
        if not covered:
            combined.append(fact)
    return combined

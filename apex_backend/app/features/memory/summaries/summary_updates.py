"""Deterministic incremental updates for the EM_USER_SUMMARY profile JSON.

A small, validated alternative to "return the complete summary": callers
describe what changed as operations on registered paths, and this module
applies them to a copy of the stored summary. It uses only
summary_registry and makes no model, Redis or Oracle calls. Nothing in the
active pipeline calls it yet.

Update format::

    {"operations": [
        {"op": "set",    "path": "profile.designation", "value": "Lead Engineer"},
        {"op": "add",    "path": "technical_skills", "value": ["Python", "SQL"]},
        {"op": "add",    "path": "current_projects",
                         "value": {"project_name": "Apex", "user_role": "Tech lead"}},
        {"op": "set",    "path": "current_projects[].status",
                         "match": {"project_name": "Apex"}, "value": "on_hold"},
        {"op": "remove", "path": "technical_skills", "value": "Perl"},
        {"op": "remove", "path": "profile.timezone"},
        {"op": "move",   "path": "current_projects",
                         "match": {"project_name": "Apex"}, "to": "previous_projects"}
    ]}

Operations:

``add``     An addition that never overwrites. Lists gain values they lack
            (case-insensitive for text; duplicates are skipped). A text or
            number field is set only when empty; a different existing value is
            a conflict that needs ``set``. An object-array item merges into the
            item with the same identity, or is appended.
``set``     A replacement (a correction). Text and number fields are replaced;
            text lists are replaced as a whole. With ``match`` on an object
            array, ``value`` patches only the fields it names.
``remove``  An explicit withdrawal. Without ``value`` the field (or matched
            item) is withdrawn; with ``value`` only those list values, or the
            field only if it still holds that value.
``move``    Moves a whole project item, with every key it holds, between
            current_projects and previous_projects.

Validation, before anything is applied: the update shape and operation
names; paths (registered, or a stored legacy alias resolved to its
registered path); types; item keys and identities; match uniqueness; and the
exclusion rules for keys and values. Paths owned by the application
(profile.login_id), mirror copies (written through their source) and
legacy fields (withdrawal only) are refused. Containers are never written
whole: object sections are changed field by field.

The update is atomic: when any operation is invalid, nothing is applied and
every error is reported. The input summary is never mutated. Keys the
operations do not name, including legacy and unregistered keys, are kept
as they are. A correction or withdrawal of a field also updates its mirror
copy and any legacy alias keys already present, so the stored summary never
holds two values for one meaning.
"""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Tuple

from app.features.memory.summaries import summary_registry as reg

OP_ADD = "add"
OP_SET = "set"
OP_REMOVE = "remove"
OP_MOVE = "move"
OPERATIONS = (OP_ADD, OP_SET, OP_REMOVE, OP_MOVE)

_UPDATE_KEYS = frozenset({"operations"})
_OP_KEYS = frozenset({"op", "path", "value", "match", "to"})

# Error codes: the whole update is rejected.
E_INVALID_FORMAT = "invalid_format"
E_UNSUPPORTED_OP = "unsupported_op"
E_UNKNOWN_PATH = "unknown_path"
E_EXCLUDED_KEY = "excluded_key"
E_EXCLUDED_VALUE = "excluded_value"
E_APPLICATION_OWNED = "application_owned"
E_MIRROR_PATH = "mirror_path"
E_LEGACY_FIELD = "legacy_field"
E_CONTAINER_PATH = "container_path"
E_MISSING_VALUE = "missing_value"
E_UNEXPECTED_VALUE = "unexpected_value"
E_INVALID_TYPE = "invalid_type"
E_EMPTY_VALUE = "empty_value"
E_UNKNOWN_ITEM_KEY = "unknown_item_key"
E_MISSING_IDENTITY = "missing_identity"
E_INVALID_MATCH = "invalid_match"
E_NO_MATCH = "no_match"
E_AMBIGUOUS_MATCH = "ambiguous_match"
E_IDENTITY_FIELD = "identity_field"
E_DUPLICATE_IDENTITY = "duplicate_identity"
E_CONFLICT = "conflict"
E_STORED_TYPE = "stored_type_conflict"

# Information codes: the operation was valid; something worth knowing happened.
I_ALIAS_RESOLVED = "alias_resolved"
I_DUPLICATE_IGNORED = "duplicate_ignored"
I_UNCHANGED = "unchanged"
I_NOT_PRESENT = "not_present"
I_LEGACY_ITEM_CONVERTED = "legacy_item_converted"
I_SYNCED = "synced"

# Field kinds.
_KIND_OBJECT = "object"            # object section: never written whole
_KIND_OBJECT_LIST = "object_list"  # array of objects with identity fields
_KIND_ITEM_FIELD = "item_field"    # field of each item of an object array
_KIND_LEAF = "leaf"                # text, number or text list outside items

_MISSING = object()


@dataclass(frozen=True)
class UpdateIssue:
    """An error or information message about one operation (index -1: the update)."""

    index: int
    op: str
    path: str
    code: str
    message: str


@dataclass
class UpdateResult:
    summary: Dict[str, Any]
    accepted: bool
    changed: bool
    errors: List[UpdateIssue] = field(default_factory=list)
    info: List[UpdateIssue] = field(default_factory=list)


class _Reject(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class _Op:
    name: str
    path: str
    spec: reg.FieldSpec
    kind: str
    value: Any
    has_value: bool
    match: Optional[Dict[str, Any]]
    to: Optional[str]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def apply_profile_update(summary: Mapping[str, Any], update: Any) -> UpdateResult:
    """Validate ``update`` and apply it to a copy of ``summary``.

    Returns the updated copy when every operation is valid, otherwise a copy
    of the original with all errors. ``summary`` itself is never modified.
    """
    if not isinstance(summary, Mapping):
        return UpdateResult({}, False, False, [UpdateIssue(
            -1, "", "", E_INVALID_FORMAT, "summary must be a JSON object")])

    operations, format_error = _operations(update)
    if format_error:
        return UpdateResult(deepcopy(dict(summary)), False, False, [format_error])

    working = deepcopy(dict(summary))
    errors: List[UpdateIssue] = []
    info: List[UpdateIssue] = []
    for index, raw in enumerate(operations):
        op_name = str(raw.get("op", "")) if isinstance(raw, dict) else ""
        path = str(raw.get("path", "")) if isinstance(raw, dict) else ""
        notes: List[Tuple[str, str]] = []
        try:
            op = _parse(raw, notes)
            path = op.path
            _apply(working, op, notes)
        except _Reject as exc:
            errors.append(UpdateIssue(index, op_name, path, exc.code, exc.message))
            continue
        info.extend(UpdateIssue(index, op_name, path, code, message) for code, message in notes)

    if errors:
        return UpdateResult(deepcopy(dict(summary)), False, False, errors, info)
    return UpdateResult(working, True, working != dict(summary), [], info)


def validate_profile_update(summary: Mapping[str, Any], update: Any) -> List[UpdateIssue]:
    """Errors ``update`` would raise against ``summary``; empty when valid."""
    return apply_profile_update(summary, update).errors


# ---------------------------------------------------------------------------
# Parsing and validation
# ---------------------------------------------------------------------------

def _operations(update: Any) -> Tuple[List[Any], Optional[UpdateIssue]]:
    def bad(message: str) -> Tuple[List[Any], UpdateIssue]:
        return [], UpdateIssue(-1, "", "", E_INVALID_FORMAT, message)

    if not isinstance(update, Mapping):
        return bad('update must be an object: {"operations": [...]}')
    extra = set(update) - _UPDATE_KEYS
    if extra:
        return bad(f"unknown update keys: {sorted(extra)}")
    operations = update.get("operations")
    if not isinstance(operations, list) or not operations:
        return bad("operations must be a non-empty list")
    return operations, None


def _kind(spec: reg.FieldSpec) -> str:
    if spec.is_item_field:
        return _KIND_ITEM_FIELD
    if spec.item_types == (reg.OBJECT,):
        return _KIND_OBJECT_LIST
    if spec.types == (reg.OBJECT,):
        return _KIND_OBJECT
    return _KIND_LEAF


def _list_path(op_or_spec_path: str, kind: str) -> str:
    """Path of the object array a list or item-field operation works on."""
    if kind == _KIND_ITEM_FIELD:
        return op_or_spec_path.rsplit("[].", 1)[0]
    return op_or_spec_path


def _identity_fields(list_path: str) -> Tuple[str, ...]:
    return tuple(
        reg.FIELDS[child].name
        for child in reg.CHILDREN.get(list_path, ())
        if reg.FIELDS[child].identity
    )


def _resolve_path(path: Any, notes: List[Tuple[str, str]]) -> str:
    if not isinstance(path, str) or not path.strip():
        raise _Reject(E_INVALID_FORMAT, "path must be a non-empty string")
    if path in reg.FIELDS:
        return path
    target = reg.resolve_alias(path, reg.ALIAS_STORED_PATH)
    if target:
        notes.append((I_ALIAS_RESOLVED, f"{path} is a legacy key for {target}"))
        return target
    for token in path.split("."):
        rule = reg.excluded_rule_for(token.removesuffix("[]"))
        if rule:
            raise _Reject(E_EXCLUDED_KEY, f"{path} holds excluded information ({rule})")
    raise _Reject(E_UNKNOWN_PATH, f"{path} is not a registered path")


def _parse(raw: Any, notes: List[Tuple[str, str]]) -> _Op:
    if not isinstance(raw, dict):
        raise _Reject(E_INVALID_FORMAT, "each operation must be an object")
    extra = set(raw) - _OP_KEYS
    if extra:
        raise _Reject(E_INVALID_FORMAT, f"unknown operation keys: {sorted(extra)}")
    name = raw.get("op")
    if name not in OPERATIONS:
        raise _Reject(E_UNSUPPORTED_OP, f"op must be one of {list(OPERATIONS)}")

    path = _resolve_path(raw.get("path"), notes)
    spec = reg.FIELDS[path]
    kind = _kind(spec)

    if not spec.model_writable:
        raise _Reject(E_APPLICATION_OWNED, f"{path} is set by the application only")
    if spec.mirror_of:
        raise _Reject(E_MIRROR_PATH, f"{path} is a copy; write {spec.mirror_of} instead")
    if spec.status == reg.LEGACY and name != OP_REMOVE:
        raise _Reject(E_LEGACY_FIELD,
                      f"{path} is legacy and only accepts withdrawals; "
                      f"write new information to {spec.prefer}")
    if kind == _KIND_OBJECT:
        raise _Reject(E_CONTAINER_PATH,
                      f"{path} is an object section; update its fields instead")

    needs_match = kind == _KIND_ITEM_FIELD or (
        kind == _KIND_OBJECT_LIST and name in (OP_SET, OP_REMOVE, OP_MOVE)
    )
    if needs_match and "match" not in raw:
        raise _Reject(E_INVALID_MATCH, f"{name} on {path} needs a match on the item identity")
    if not needs_match and "match" in raw:
        raise _Reject(E_INVALID_MATCH, f"{name} on {path} takes no match")
    list_path = _list_path(path, kind) if needs_match or kind == _KIND_OBJECT_LIST else ""
    match = _parse_match(raw.get("match"), list_path) if needs_match else None

    to = None
    if name == OP_MOVE:
        if kind != _KIND_OBJECT_LIST or path not in reg.PROJECT_SECTIONS:
            raise _Reject(E_UNSUPPORTED_OP, "move works only on current_projects and previous_projects")
        to = raw.get("to")
        if to not in reg.PROJECT_SECTIONS or to == path:
            raise _Reject(E_INVALID_FORMAT, "move needs 'to': the other project section")
    elif "to" in raw:
        raise _Reject(E_INVALID_FORMAT, "'to' is only used by move")

    has_value = "value" in raw
    if name in (OP_ADD, OP_SET) and not has_value:
        raise _Reject(E_MISSING_VALUE, f"{name} on {path} needs a value")
    if has_value and (name == OP_MOVE or (name == OP_REMOVE and kind == _KIND_OBJECT_LIST)):
        raise _Reject(E_UNEXPECTED_VALUE, f"{name} on {path} takes no value")

    value: Any = None
    if has_value:
        if kind == _KIND_OBJECT_LIST:
            value = _parse_items(raw["value"], path, name, match)
        else:
            value = _normalize_value(spec, raw["value"], name)
    return _Op(name, path, spec, kind, value, has_value, match, to)


def _parse_match(match: Any, list_path: str) -> Dict[str, Any]:
    identity = _identity_fields(list_path)
    if not isinstance(match, dict) or not match:
        raise _Reject(E_INVALID_MATCH, f"match must be an object with {list(identity)}")
    if set(match) != set(identity):
        raise _Reject(E_INVALID_MATCH,
                      f"match on {list_path} must give exactly {list(identity)}")
    cleaned: Dict[str, Any] = {}
    for key, value in match.items():
        if reg.json_type(value) not in (reg.STRING, reg.NUMBER):
            raise _Reject(E_INVALID_MATCH, f"match value for {key} must be text or a number")
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise _Reject(E_INVALID_MATCH, f"match value for {key} is empty")
        cleaned[key] = value
    return cleaned


def _check_text(path: str, text: str) -> str:
    text = text.strip()
    if not text:
        raise _Reject(E_EMPTY_VALUE, f"{path} cannot be empty; use remove to withdraw")
    rule = reg.excluded_rule_for_value(text)
    if rule:
        raise _Reject(E_EXCLUDED_VALUE, f"value for {path} holds excluded information ({rule})")
    return text


def _normalize_value(spec: reg.FieldSpec, value: Any, op_name: str) -> Any:
    """Validated, trimmed value for a text, number or text-list field."""
    if reg.ARRAY in spec.types:
        items = value if isinstance(value, list) else [value]
        if not items:
            raise _Reject(E_EMPTY_VALUE, f"{spec.path} needs at least one value")
        cleaned: List[str] = []
        for item in items:
            if reg.json_type(item) not in spec.item_types:
                raise _Reject(E_INVALID_TYPE,
                              f"{spec.path} accepts {reg.type_label(spec)}, not {reg.json_type(item)}")
            text = _check_text(spec.path, item)
            if not any(_same(text, existing) for existing in cleaned):
                cleaned.append(text)
        return cleaned

    value_type = reg.json_type(value)
    if value_type not in spec.types:
        raise _Reject(E_INVALID_TYPE,
                      f"{spec.path} accepts {reg.type_label(spec)}, not {value_type or 'null'}")
    if value_type == reg.NUMBER and not math.isfinite(value):
        raise _Reject(E_INVALID_TYPE, f"{spec.path} needs a finite number")
    if value_type == reg.STRING:
        return _check_text(spec.path, value)
    return value


def _item_key(list_path: str, key: Any) -> str:
    """Registered field name for a key of an object-array item."""
    key = str(key)
    if f"{list_path}[].{key}" in reg.FIELDS:
        return key
    target = reg.resolve_alias(f"{list_path}[].{key}", reg.ALIAS_STORED_PATH)
    if target:
        return reg.FIELDS[target].name
    if reg.is_excluded_key(key):
        raise _Reject(E_EXCLUDED_KEY,
                      f"{key} holds excluded information ({reg.excluded_rule_for(key)})")
    raise _Reject(E_UNKNOWN_ITEM_KEY, f"{key} is not a registered field of {list_path} items")


def _parse_item(item: Any, list_path: str, require_identity: bool) -> Dict[str, Any]:
    if not isinstance(item, dict) or not item:
        raise _Reject(E_INVALID_TYPE, f"items of {list_path} must be non-empty objects")
    cleaned: Dict[str, Any] = {}
    for raw_key, raw_value in item.items():
        key = _item_key(list_path, raw_key)
        value = _normalize_value(reg.FIELDS[f"{list_path}[].{key}"], raw_value, OP_SET)
        if key in cleaned and not _same(cleaned[key], value):
            raise _Reject(E_CONFLICT, f"{list_path} item gives {key} twice with different values")
        cleaned[key] = value
    if require_identity:
        missing = [f for f in _identity_fields(list_path) if f not in cleaned]
        if missing:
            raise _Reject(E_MISSING_IDENTITY, f"{list_path} items need {missing}")
    return cleaned


def _parse_items(value: Any, list_path: str, op_name: str,
                 match: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if op_name == OP_SET:
        patch = _parse_item(value, list_path, require_identity=False)
        for key in _identity_fields(list_path):
            if key in patch and not _same(patch[key], match[key]):
                raise _Reject(E_IDENTITY_FIELD,
                              f"rename an item with set on {list_path}[].{key}, not a patch")
        return [patch]
    items = value if isinstance(value, list) else [value]
    if not items:
        raise _Reject(E_EMPTY_VALUE, f"{list_path} needs at least one item")
    return [_parse_item(item, list_path, require_identity=True) for item in items]


# ---------------------------------------------------------------------------
# Comparison and navigation
# ---------------------------------------------------------------------------

def _same(a: Any, b: Any) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().casefold() == b.strip().casefold()
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    return a == b


def _is_empty(value: Any) -> bool:
    return value is _MISSING or value is None or value == "" or value == [] or value == {}


def _split(path: str) -> Tuple[Optional[str], str]:
    if "." not in path:
        return None, path
    parent, key = path.rsplit(".", 1)
    return parent, key


def _object_at(summary: Dict[str, Any], path: Optional[str], create: bool) -> Optional[Dict[str, Any]]:
    """The object at a dotted path without [], creating it when asked."""
    node: Dict[str, Any] = summary
    if path is None:
        return node
    for key in path.split("."):
        child = node.get(key, _MISSING)
        if child is _MISSING or child is None:
            if not create:
                return None
            child = node[key] = {}
        if not isinstance(child, dict):
            raise _Reject(E_STORED_TYPE, f"stored {key} is not an object; it is left unchanged")
        node = child
    return node


def _list_at(summary: Dict[str, Any], list_path: str, create: bool) -> Optional[List[Any]]:
    parent_path, key = _split(list_path)
    container = _object_at(summary, parent_path, create)
    if container is None:
        return None
    current = container.get(key, _MISSING)
    if current is _MISSING or current is None:
        if not create:
            return None
        current = container[key] = []
    if not isinstance(current, list):
        raise _Reject(E_STORED_TYPE, f"stored {list_path} is not a list; it is left unchanged")
    return current


def _item_alias_keys(list_path: str, field_name: str) -> List[str]:
    """Legacy item keys meaning this field, e.g. "name" for project_name."""
    prefix = f"{list_path}[]."
    return [
        alias.alias[len(prefix):]
        for alias in reg.aliases_for(f"{prefix}{field_name}")
        if alias.kind == reg.ALIAS_STORED_PATH and alias.alias.startswith(prefix)
    ]


def _identity_value(item: Any, list_path: str, field_name: str) -> Any:
    if isinstance(item, dict):
        if not _is_empty(item.get(field_name, _MISSING)):
            return item[field_name]
        for key in _item_alias_keys(list_path, field_name):
            if not _is_empty(item.get(key, _MISSING)):
                return item[key]
        return _MISSING
    spec = reg.FIELDS[list_path]
    identity = _identity_fields(list_path)
    if (isinstance(item, str) and reg.STRING in spec.legacy_item_types
            and identity == (field_name,)):
        return item
    return _MISSING


def _matches(item: Any, list_path: str, match: Mapping[str, Any]) -> bool:
    for key, wanted in match.items():
        current = _identity_value(item, list_path, key)
        if current is _MISSING or not _same(current, wanted):
            return False
    return True


def _matching(items: List[Any], list_path: str, match: Mapping[str, Any]) -> List[int]:
    return [index for index, item in enumerate(items) if _matches(item, list_path, match)]


def _one_match(items: Optional[List[Any]], list_path: str, match: Mapping[str, Any]) -> int:
    found = _matching(items or [], list_path, match)
    if not found:
        raise _Reject(E_NO_MATCH, f"no {list_path} item matches {match}")
    if len(found) > 1:
        raise _Reject(E_AMBIGUOUS_MATCH, f"{len(found)} {list_path} items match {match}")
    return found[0]


def _as_object(items: List[Any], index: int, list_path: str,
               notes: List[Tuple[str, str]]) -> Dict[str, Any]:
    item = items[index]
    if isinstance(item, dict):
        return item
    identity = _identity_fields(list_path)[0]
    items[index] = {identity: item}
    notes.append((I_LEGACY_ITEM_CONVERTED,
                  f"legacy text item {item!r} stored as {{{identity!r}: {item!r}}}"))
    return items[index]


# ---------------------------------------------------------------------------
# Applying
# ---------------------------------------------------------------------------

def _apply(summary: Dict[str, Any], op: _Op, notes: List[Tuple[str, str]]) -> None:
    if op.kind == _KIND_LEAF:
        _apply_leaf(summary, op, notes)
    elif op.kind == _KIND_ITEM_FIELD:
        _apply_item_field(summary, op, notes)
    elif op.name == OP_ADD:
        _add_items(summary, op, notes)
    elif op.name == OP_SET:
        _patch_item(summary, op, notes)
    elif op.name == OP_REMOVE:
        _remove_items(summary, op, notes)
    else:
        _move_item(summary, op, notes)


def _apply_value(container: Optional[Dict[str, Any]], key: str, spec: reg.FieldSpec,
                 op_name: str, value: Any, has_value: bool,
                 notes: List[Tuple[str, str]], *, effective: Any = _MISSING,
                 keep_empty_list: bool = False) -> bool:
    """Apply one operation to ``container[key]``; return True when it changed.

    ``effective`` is the value a legacy alias holds when the field itself is
    empty, so additions and guarded withdrawals see it.
    """
    current = container.get(key, _MISSING) if container is not None else _MISSING
    if reg.ARRAY in spec.types:
        return _apply_list(container, key, spec, op_name, value, has_value, current,
                           notes, keep_empty_list)

    seen = current if not _is_empty(current) else effective
    if op_name == OP_ADD:
        if _is_empty(seen):
            container[key] = value
            return True
        if _same(seen, value):
            notes.append((I_UNCHANGED, f"{spec.path} already holds {value!r}"))
            return False
        raise _Reject(E_CONFLICT, f"{spec.path} already holds {seen!r}; use set to correct it")
    if op_name == OP_SET:
        if current is not _MISSING and current == value:
            notes.append((I_UNCHANGED, f"{spec.path} already holds {value!r}"))
            return False
        container[key] = value
        return True
    # remove
    if _is_empty(seen):
        notes.append((I_NOT_PRESENT, f"{spec.path} holds nothing to withdraw"))
        return False
    if has_value and not _same(seen, value):
        raise _Reject(E_CONFLICT, f"{spec.path} holds {seen!r}, not {value!r}")
    if container is not None and key in container:
        del container[key]
        return True
    return False


def _apply_list(container: Optional[Dict[str, Any]], key: str, spec: reg.FieldSpec,
                op_name: str, value: Any, has_value: bool, current: Any,
                notes: List[Tuple[str, str]], keep_empty_list: bool) -> bool:
    if current is not _MISSING and current is not None and not isinstance(current, list):
        raise _Reject(E_STORED_TYPE, f"stored {spec.path} is not a list; it is left unchanged")
    existing: List[Any] = list(current) if isinstance(current, list) else []

    if op_name == OP_ADD:
        added = [v for v in value if not any(_same(v, e) for e in existing)]
        skipped = [v for v in value if v not in added]
        if skipped:
            notes.append((I_DUPLICATE_IGNORED, f"{spec.path} already has {skipped}"))
        if not added:
            return False
        container[key] = existing + added
        return True
    if op_name == OP_SET:
        if existing == value and isinstance(current, list):
            notes.append((I_UNCHANGED, f"{spec.path} already holds {value!r}"))
            return False
        container[key] = list(value)
        return True
    # remove
    if not existing:
        notes.append((I_NOT_PRESENT, f"{spec.path} holds nothing to withdraw"))
        return False
    if not has_value:
        if keep_empty_list:
            container[key] = []
        else:
            del container[key]
        return True
    absent = [v for v in value if not any(_same(v, e) for e in existing)]
    if absent:
        notes.append((I_NOT_PRESENT, f"{spec.path} does not hold {absent}"))
    remaining = [e for e in existing if not any(_same(e, v) for v in value)]
    if remaining == existing:
        return False
    container[key] = remaining
    return True


def _alias_value(summary: Dict[str, Any], path: str) -> Any:
    """First non-empty value stored under a mirror copy or legacy alias of ``path``."""
    copies = [s.path for s in reg.iter_fields() if s.mirror_of == path]
    copies += [a.alias for a in reg.aliases_for(path)
               if a.kind == reg.ALIAS_STORED_PATH and "[]" not in a.alias]
    for copy_path in copies:
        parent, key = _split(copy_path)
        try:
            container = _object_at(summary, parent, create=False)
        except _Reject:
            continue
        if container is not None and not _is_empty(container.get(key, _MISSING)):
            return container[key]
    return _MISSING


def _sync_copies(summary: Dict[str, Any], path: str, op_name: str, value: Any,
                 notes: List[Tuple[str, str]]) -> None:
    """After a correction or withdrawal, update mirror copies and legacy aliases."""
    mirrors = [s.path for s in reg.iter_fields() if s.mirror_of == path]
    legacy = [a.alias for a in reg.aliases_for(path)
              if a.kind == reg.ALIAS_STORED_PATH and "[]" not in a.alias]
    for target in mirrors + legacy:
        parent, key = _split(target)
        is_mirror = target in mirrors
        try:
            container = _object_at(summary, parent, create=is_mirror and op_name != OP_REMOVE)
        except _Reject:
            continue  # a legacy container of another type is left alone
        if container is None:
            continue
        present = key in container
        if op_name == OP_REMOVE:
            if present:
                del container[key]
                notes.append((I_SYNCED, f"withdrew {target} with {path}"))
        elif is_mirror or present:
            if container.get(key, _MISSING) != value:
                container[key] = value
                notes.append((I_SYNCED, f"set {target} with {path}"))


def _apply_leaf(summary: Dict[str, Any], op: _Op, notes: List[Tuple[str, str]]) -> None:
    parent, key = _split(op.path)
    creating = op.name in (OP_ADD, OP_SET)
    container = _object_at(summary, parent, create=creating)
    is_list = reg.ARRAY in op.spec.types
    effective = _MISSING if is_list else _alias_value(summary, op.path)
    changed = _apply_value(container, key, op.spec, op.name, op.value, op.has_value, notes,
                           effective=effective, keep_empty_list=parent is None)
    if is_list:
        return
    if op.name == OP_REMOVE:
        _sync_copies(summary, op.path, OP_REMOVE, None, notes)
    elif changed:
        sync_op = OP_SET if op.name == OP_SET else OP_ADD
        # An addition fills mirrors only; legacy aliases change on corrections.
        if sync_op == OP_SET:
            _sync_copies(summary, op.path, OP_SET, container[key], notes)
        else:
            for mirror in (s for s in reg.iter_fields() if s.mirror_of == op.path):
                mirror_parent, mirror_key = _split(mirror.path)
                target = _object_at(summary, mirror_parent, create=True)
                target[mirror_key] = container[key]
                notes.append((I_SYNCED, f"set {mirror.path} with {op.path}"))


def _apply_item_field(summary: Dict[str, Any], op: _Op, notes: List[Tuple[str, str]]) -> None:
    list_path = _list_path(op.path, op.kind)
    field_name = op.spec.name
    items = _list_at(summary, list_path, create=False)

    if op.name == OP_REMOVE:
        if op.spec.identity:
            raise _Reject(E_IDENTITY_FIELD,
                          f"{op.path} identifies the item; remove the item from {list_path}")
        found = _matching(items or [], list_path, op.match)
        if not found:
            notes.append((I_NOT_PRESENT, f"no {list_path} item matches {op.match}"))
            return
        if len(found) > 1:
            raise _Reject(E_AMBIGUOUS_MATCH, f"{len(found)} {list_path} items match {op.match}")
        index = found[0]
    else:
        index = _one_match(items, list_path, op.match)

    if op.spec.identity and op.name != OP_REMOVE:
        renamed = dict(op.match, **{field_name: op.value})
        others = [i for i in _matching(items, list_path, renamed) if i != index]
        if others:
            raise _Reject(E_DUPLICATE_IDENTITY, f"another {list_path} item already matches {renamed}")

    item = _as_object(items, index, list_path, notes)
    alias_keys = _item_alias_keys(list_path, field_name)
    effective = _MISSING
    if reg.ARRAY not in op.spec.types:
        effective = next((item[k] for k in alias_keys if not _is_empty(item.get(k, _MISSING))),
                         _MISSING)
    changed = _apply_value(item, field_name, op.spec, op.name, op.value, op.has_value, notes,
                           effective=effective)
    if reg.ARRAY in op.spec.types:
        return
    for alias_key in alias_keys:
        if alias_key not in item:
            continue
        if op.name == OP_REMOVE:
            del item[alias_key]
            notes.append((I_SYNCED, f"withdrew legacy {alias_key} with {op.path}"))
        elif op.name == OP_SET and changed and item[alias_key] != item[field_name]:
            item[alias_key] = item[field_name]
            notes.append((I_SYNCED, f"set legacy {alias_key} with {op.path}"))


def _merge_into(item: Dict[str, Any], values: Dict[str, Any], list_path: str,
                op_name: str, notes: List[Tuple[str, str]]) -> None:
    identity = set(_identity_fields(list_path))
    for key, value in values.items():
        if key in identity:
            if _is_empty(item.get(key, _MISSING)):
                item[key] = value  # matched through a legacy key; add the registered one
            continue
        spec = reg.FIELDS[f"{list_path}[].{key}"]
        alias_keys = _item_alias_keys(list_path, key)
        effective = next((item[k] for k in alias_keys if not _is_empty(item.get(k, _MISSING))),
                         _MISSING)
        changed = _apply_value(item, key, spec, op_name, value, True, notes, effective=effective)
        if op_name == OP_SET and changed and reg.ARRAY not in spec.types:
            for alias_key in alias_keys:
                if alias_key in item and item[alias_key] != value:
                    item[alias_key] = value
                    notes.append((I_SYNCED, f"set legacy {alias_key} with {spec.path}"))


def _add_items(summary: Dict[str, Any], op: _Op, notes: List[Tuple[str, str]]) -> None:
    items = _list_at(summary, op.path, create=True)
    identity = _identity_fields(op.path)
    for value in op.value:
        match = {key: value[key] for key in identity}
        found = _matching(items, op.path, match)
        if len(found) > 1:
            raise _Reject(E_AMBIGUOUS_MATCH, f"{len(found)} {op.path} items match {match}")
        if not found:
            items.append(deepcopy(value))
            continue
        item = _as_object(items, found[0], op.path, notes)
        _merge_into(item, value, op.path, OP_ADD, notes)


def _patch_item(summary: Dict[str, Any], op: _Op, notes: List[Tuple[str, str]]) -> None:
    items = _list_at(summary, op.path, create=False)
    index = _one_match(items, op.path, op.match)
    item = _as_object(items, index, op.path, notes)
    _merge_into(item, op.value[0], op.path, OP_SET, notes)


def _remove_items(summary: Dict[str, Any], op: _Op, notes: List[Tuple[str, str]]) -> None:
    items = _list_at(summary, op.path, create=False)
    found = _matching(items or [], op.path, op.match)
    if not found:
        notes.append((I_NOT_PRESENT, f"no {op.path} item matches {op.match}"))
        return
    for index in reversed(found):
        del items[index]


def _move_item(summary: Dict[str, Any], op: _Op, notes: List[Tuple[str, str]]) -> None:
    source = _list_at(summary, op.path, create=False)
    index = _one_match(source, op.path, op.match)
    target = _list_at(summary, op.to, create=True)
    if _matching(target, op.to, op.match):
        raise _Reject(E_DUPLICATE_IDENTITY, f"{op.to} already has an item matching {op.match}")
    target.append(source.pop(index))


__all__ = [
    "OPERATIONS", "OP_ADD", "OP_MOVE", "OP_REMOVE", "OP_SET",
    "UpdateIssue", "UpdateResult", "apply_profile_update", "validate_profile_update",
]

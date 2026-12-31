"""Facts about the user, and the checks each must pass before it is saved.

A fact comes from one of two sources: the profile model (MODEL) or the
per-turn memory extraction (EXTRACTED). The second gives only key and value,
so it needs more proof before it may replace a stored value.

Every check looks at the user's own message, never at what the model claims.
Replacing a value keeps no history, so a doubtful fact is refused.

Pure functions: no model, Redis or Oracle calls. Nothing here is logged;
refusals carry a path and a reason code only.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from app.features.memory.summaries import summary_registry as reg
from app.features.memory.summaries import summary_updates as updates

MODEL = "model"
EXTRACTED = "extracted"

STATE = "state"
CORRECTION = "correction"
CHANGE = "change"
WITHDRAW = "withdraw"
INTENTS = (STATE, CORRECTION, CHANGE, WITHDRAW)

# Reasons a fact is refused. Those in RETRYABLE are formatting or wording
# mistakes the model can repair; the others are decisions and are final.
R_FORMAT = "invalid_format"
R_FIELD = "unknown_field"
R_VALUE = "invalid_value"
R_UNSUPPORTED = "not_in_message"
R_EXCLUDED = "excluded"
R_PROTECTED = "protected"
R_UNCERTAIN = "uncertain"
R_FUTURE = "not_yet_true"
R_QUESTION = "question"
R_ONE_OFF = "one_off"
R_OTHER_PERSON = "about_someone_else"
R_NEGATED = "negated"
R_PAST = "past"
R_NO_WITHDRAWAL = "no_withdrawal_in_message"
R_PERSONAL = "personal"
RETRYABLE = frozenset({R_FORMAT, R_FIELD, R_VALUE, R_UNSUPPORTED})

MAX_FACTS = 40
# Above this a message is probably pasted text, which may be about anyone.
LONG_MESSAGE_CHARS = 1500

PERSON_FIELDS = frozenset({
    "profile.name", "profile.preferred_name",
    "team_structure.manager", "team_structure.skip_level_manager",
})
PEOPLE_LISTS = frozenset({
    "team_structure.teammates", "team_structure.direct_reports",
    "team_structure.stakeholders",
})
# Lists of whole statements, as opposed to lists of names such as skills.
STATEMENT_LISTS = frozenset(
    spec.path for spec in reg.iter_fields()
    if spec.types == (reg.ARRAY,) and spec.item_types == (reg.STRING,)
    and (spec.name == reg.NOTES_KEY or spec.path in {
        "constraints", "professional_goals", reg.FALLBACK_SECTION,
        "professional_experience.work_style", "professional_experience.achievements",
        "technical_preferences.coding_conventions",
    })
)
# The value itself must be in the user's words; a matching quote is not enough.
_STRICT_NAMES = frozenset({
    "name", "preferred_name", "manager", "skip_level_manager", "company",
    "project_name", "institution", "client",
})
# Statements about the future are what these fields are for.
_FUTURE_ALLOWED = ("professional_goals", "profile.professional_interests",
                   "response_preferences", "current_projects", "constraints")


@dataclass(frozen=True)
class Fact:
    path: str
    value: Any = None
    intent: str = STATE
    old_value: Optional[str] = None
    quote: str = ""
    source: str = MODEL
    item: Optional[Dict[str, Any]] = None  # identity, for one field of a record
    can_replace: bool = True   # may overwrite a different stored value
    new_job: bool = False      # a company change that is a new job
    erase: bool = False        # a withdrawn project never was the user's


@dataclass(frozen=True)
class Refusal:
    path: str
    reason: str
    raw: Any = field(default=None, repr=False)  # for the repair request; never logged


class _Refuse(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------

_APOSTROPHES = re.compile(r"[\u2018\u2019\u02bc`\u00b4]")
_TOKEN = re.compile(r"[^\W_]+(?:[+#]+)?", re.UNICODE)
_SENTENCES = re.compile(r"(?:(?<=[.!?])\s+|[\n;]+)")
_STOPWORDS = frozenset("a an the of at in on and or for to with my is as by from".split())
_NEGATIVES = frozenset("not no never cannot cant dont doesnt isnt without wont mustnt".split())


def plain(text: Any) -> str:
    """Lower-case text with one kind of apostrophe and single spaces."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    return " ".join(_APOSTROPHES.sub("'", text).casefold().split())


def tokens(text: Any) -> List[str]:
    return _TOKEN.findall(plain(text).replace("'", ""))


def content_tokens(text: Any) -> List[str]:
    found = tokens(text)
    return [t for t in found if t not in _STOPWORDS] or found


def sentences(message: str) -> List[str]:
    return [part.strip() for part in _SENTENCES.split(message or "") if part.strip()]


def _token_in(token: str, words: Sequence[str], strict: bool) -> bool:
    if token in words:
        return True
    if len(token) < 4 or any(c.isdigit() for c in token):
        return not strict and len(token) == 3 and token.isalpha() and any(
            w.startswith(token) for w in words)
    for word in words:
        if len(word) < 3 or any(c.isdigit() for c in word):
            continue
        if not strict and (word.startswith(token) or token.startswith(word)):
            return True  # "dev" / "developer"
        if len(word) >= 4 and SequenceMatcher(None, token, word).ratio() >= 0.85:
            return True  # a typing mistake
    return False


def mentioned(value: Any, text: str, *, strict: bool = True) -> bool:
    """True when every word of ``value`` is in ``text``."""
    wanted, words = content_tokens(value), tokens(text)
    if not wanted or not words:
        return False
    if all(_token_in(token, words, strict) for token in wanted):
        return True
    joined = "".join(wanted)
    if len(joined) < 6:
        return False
    # "ApexGPT" / "apex gpt": the same letters over whole words.
    for start in range(len(words)):
        run = ""
        for word in words[start:start + 6]:
            run += word
            if run == joined:
                return True
    return False


def quote_matches(quote: str, message: str) -> bool:
    """True when ``quote`` is the user's wording, allowing small differences."""
    wanted, words = tokens(quote), tokens(message)
    if len(wanted) < 2:
        return False
    if " ".join(wanted) in " ".join(words):
        return True
    return sum(_token_in(t, words, True) for t in wanted) / len(wanted) >= 0.8


def similar_spelling(a: Any, b: Any) -> bool:
    return SequenceMatcher(None, " ".join(tokens(a)), " ".join(tokens(b))).ratio() >= 0.85


def is_shorter_form(new: Any, stored: Any) -> bool:
    """"Parag" is a shorter form of "Parag Nadge"."""
    new_words, stored_words = set(tokens(new)), set(tokens(stored))
    return bool(new_words) and new_words < stored_words


def same_polarity(a: Any, b: Any) -> bool:
    return bool(_NEGATIVES & set(tokens(a))) == bool(_NEGATIVES & set(tokens(b)))


# ---------------------------------------------------------------------------
# What a sentence says about a fact (patterns run on plain text without ')
# ---------------------------------------------------------------------------

_UNCERTAIN = re.compile(
    r"\b(?:might|maybe|perhaps|possibly|probably|not sure|unsure|i think|i guess|"
    r"i dont think|i dont know|likely to|would be|may (?:be|become|get|have|join|move|switch|"
    r"change|not|leave|take|go|start|shift))\b")
_FUTURE = re.compile(
    r"\b(?:will|ill|going to|gonna|planning|plan to|want to|hope to|hoping|"
    r"would like to|thinking (?:of|about)|considering|about to)\b")
_ALREADY_TRUE = re.compile(r"\b(?:from (?:now|today)|as of (?:now|today)|now on)\b")
_ONE_OFF = re.compile(
    r"\b(?:pretend|imagine|suppose|assume|assuming|hypothetical(?:ly)?|role ?play|"
    r"act as|lets say|fictional|dummy|a story|this time|just once|"
    r"(?:for|in) this (?:email|mail|letter|chat|conversation|task|draft|message|"
    r"document|one|story|scenario|example|case|answer|reply|response|question)|"
    r"in the (?:story|scenario|example))\b")
_ASKS = re.compile(
    r"^(?:so |and |but |hey |hi |ok |okay )?(?:"
    r"(?:is|are|was|were|am) (?:my|i|he|she|it|this|that|the|there)\b|"
    r"(?:who|whos|whose|whats|what is|what are)\b|"
    r"(?:do|does|did) (?:i|you|my|he|she|we)\b)")
_ASKS_WITH_MARK = re.compile(
    r"^(?:when|where|why|how|what|which|should|shall|has|have|is|are|does)\b.*\?\s*$")
_OTHERS_MANAGER = re.compile(
    r"(?:\b(?:his|her|their|your)|\b(?!(?:team|project|department|group|company|unit|"
    r"it|he|she|that|this|who|there|today|name|what|let)')[^\W\d_]+'s)\s+"
    r"(?:(?:new|old|direct|reporting|line)\s+){0,2}(?:manager|boss|company|employer|"
    r"designation|title|role|location|department|team)\b")
_MY_OWN = re.compile(
    r"\b(?:my|our) (?:(?:new|old|current|direct|reporting|line) )*(?:manager|boss|company|"
    r"employer|designation|title|role|location|department|team)\b")
_FIRST_PERSON = re.compile(
    r"\b(?:i|im|ive|ill|id|my|me|mine|myself|we|our|us|mera|meri|mere|main|mai|hum|hamara)\b")
_WITHDRAWN = re.compile(
    r"\b(?:not|no|no longer|dont|doesnt|didnt|isnt|arent|wasnt|never|stop|stopped|left|"
    r"leaving|quit|resigned|remove|delete|forget|drop|dropped|anymore|any more|ended|"
    r"finished|completed|closed|cancelled|canceled|wrong|incorrect|mistake|nahi|nahin)\b")
_ERASED = re.compile(r"\b(?:never|wrong|incorrect|mistake|remove|delete|forget)\b")
_ENDED = re.compile(
    r"\b(?:finished|completed|wrapped up|ended|closed|cancelled|canceled|handed over|"
    r"used to|no longer|stopped|left|previous(?:ly)?|earlier|last (?:year|month|week))\b")
_NEW_JOB = re.compile(
    r"\b(?:joined|joining|new (?:job|company|employer|organi[sz]ation)|"
    r"(?:moved|switched|shifted|changed) (?:to|jobs?|compan(?:y|ies)|from)|"
    r"now (?:work|working|at|with|in)|started (?:at|with|working)|left|resigned|quit)\b")
_PERSONAL = re.compile(
    r"\b(?:medical leave|treatment|surgery|hospital\w*|sick|illness|pregnan\w*|"
    r"diagnos\w*|maternity|paternity|leave (?:for|from|on|request|approval)|on leave|"
    r"(?:need|want|take|taking) (?:\w+ ){0,3}leave)\b")
_YES = re.compile(r"^(?:yes|yep|yeah|yup|correct|right|exactly|thats right|thats correct|"
                  r"sure|ok|okay|haan|ha|ji)\b")
_OFFER = re.compile(r"\b(?:shall i|should i|would you like|do you want|want me to|can i)\b")
_OFFER_TO_SAVE = re.compile(r"\b(?:update|save|note|remember|record|change)\b")

_NEGATION = r"(?:not|no longer|isnt|arent|wasnt|dont|doesnt|didnt|never|stopped|instead of|rather than|left|quit)"
_PAST = r"(?:was|used to be|previously|formerly|former|earlier|old)"

# Words that show an extracted value really is about this field of the user.
_MY_MANAGER = (r"(?:\b(?:my|our|mera|meri|new|current|reporting) (?:\w+ )?(?:managers?|boss)\b|"
               r"^managers?\b|\b(?:i|we) (?:now |currently )?report to\b|\bim (?:now )?reporting to\b)")
_I_AM = r"\b(?:i|im|ive|we|weve)\b(?: \w+){0,3}? "
_CUES: Mapping[str, "re.Pattern[str]"] = {
    path: re.compile(pattern) for path, pattern in {
        "team_structure.manager": _MY_MANAGER,
        "team_structure.manager_role": _MY_MANAGER,
        "team_structure.team": r"\b(?:(?:my|our) (?:\w+ )?|new )(?:team|squad)\b",
        "profile.name": r"\b(?:my (?:\w+ )?name|call me|im called|i am called)\b",
        "profile.designation":
            r"\b(?:promoted|my (?:\w+ )?(?:role|title|position|designation)|"
            r"(?:im|i am) (?:now )?(?:an?|the|working as)|(?:work|working|joined)\b.* as)\b",
        "profile.company":
            _I_AM + r"?(?:work(?:ing)? (?:at|for|in)|joined|(?:moved|switched) to|at)\b|"
            r"\bmy (?:\w+ )?(?:company|employer)\b",
        "profile.department": r"\b(?:my (?:\w+ )?|new |the )(?:department|dept|division)\b|"
                              + _I_AM + r"\w* ?(?:department|dept|division)\b",
        "profile.location":
            _I_AM + r"?(?:based|located|live|living|relocated|moved to|shifted to|"
            r"work(?:ing)? from)\b|\bmy (?:\w+ )?location\b",
        "professional_experience.years_of_experience": r"\b(?:experience|years?)\b",
    }.items()
}
_ON_A_PROJECT = re.compile(r"\b(?:project|on|for)\b")


def _flat(text: str) -> str:
    return plain(text).replace("'", "")


def _phrase(value: Any) -> Optional[str]:
    words = tokens(value)
    return r"\W+".join(re.escape(w) for w in words) if words else None


def is_negated(value: Any, sentence: str) -> bool:
    """"not Parag, its Pranjali" negates Parag, not Pranjali."""
    phrase = _phrase(value)
    if not phrase:
        return False
    text = _flat(sentence)
    gap = r"(?:\s+(?!(?:but|its|it|is|now|and|just|only|hes|shes|so|then|because|since)\b)[^\s,.;:]+){0,3}\s+"
    if not re.search(rf"\b{_NEGATION}{gap}{phrase}(?!\w)", text):
        if not re.search(rf"\b{phrase} (?:is|are) (?:no longer|not)\b", text):
            return False
    # Also said positively elsewhere in the sentence?
    return not re.search(rf"\b(?:but|its|it is|now)\s+{phrase}(?!\w)", text)


def is_past(value: Any, sentence: str) -> bool:
    phrase = _phrase(value)
    link = r"(?:(?:an?|the|at|with|in|called|named|manager|boss|company|is|was)\s+)*"
    return bool(phrase and re.search(rf"\b{_PAST}\s+{link}{phrase}(?!\w)", _flat(sentence)))


def _relevant(value_text: str, quote: str, message: str) -> List[str]:
    """Sentences that state the fact; the whole message when none stands out."""
    parts = sentences(message)
    if value_text:
        hits = [s for s in parts if mentioned(value_text, s, strict=False)]
        if hits:
            return hits
    wanted = set(content_tokens(quote or value_text))
    if wanted:
        scored = [(len(wanted & set(tokens(s))), s) for s in parts]
        best = max((score for score, _ in scored), default=0)
        if best:
            return [s for score, s in scored if score == best]
    return parts


def _clause(value_text: str, sentence: str) -> str:
    """The part between commas that holds the value, else the whole sentence.

    "My manager is Pranjali, I will share the details" is not about the future.
    """
    if value_text:
        for part in re.split(r"[,:]\s+|\s+but\s+", sentence):
            if mentioned(value_text, part, strict=False):
                return part
    return sentence


def _allows_future(path: str) -> bool:
    return path.startswith(_FUTURE_ALLOWED) or path.endswith((".end_date", ".notes"))


def _sentence_problem(fact: Fact, value_text: str, sentence: str) -> Optional[str]:
    text = _flat(sentence)
    if _ONE_OFF.search(text):
        return R_ONE_OFF
    clause = _flat(_clause(value_text, sentence))
    if _ASKS.search(text):
        return R_QUESTION
    if text.endswith("?"):
        # "How do I greet my new manager Pranjali?" still says who it is.
        named = value_text and _MY_OWN.search(text) and re.search(
            rf"\b(?:manager|boss) {_phrase(value_text)}(?!\w)", text)
        if _ASKS_WITH_MARK.search(text) and not named:
            return R_QUESTION
        if clause.endswith("?") and (len(tokens(clause)) <= 3
                                     or re.match(r"(?:so )?(?:my|i|im)\b", clause)):
            return R_QUESTION  # "Pranjali?", "My manager is Pranjali?"
    if _UNCERTAIN.search(clause) or re.search(r"\bif (?:i|my|we)\b", text):
        return R_UNCERTAIN
    if (_FUTURE.search(clause) and not _ALREADY_TRUE.search(text)
            and not _allows_future(fact.path)):
        return R_FUTURE
    if (fact.path in _CUES and _OTHERS_MANAGER.search(plain(sentence))
            and not _MY_OWN.search(text)):
        return R_OTHER_PERSON
    if fact.intent != WITHDRAW and value_text and fact.path not in STATEMENT_LISTS:
        if is_negated(value_text, sentence):
            return R_NEGATED
        if reg.ARRAY not in reg.FIELDS[fact.path].types and is_past(value_text, sentence):
            return R_PAST
    return None


def _check_sentences(fact: Fact, value_text: str, message: str) -> None:
    """Refuse the fact unless one sentence states it plainly."""
    problems = [_sentence_problem(fact, value_text, s)
                for s in _relevant(value_text, fact.quote, message)]
    if problems and all(problems):
        raise _Refuse(problems[0])


# ---------------------------------------------------------------------------
# "yes" to the assistant's question
# ---------------------------------------------------------------------------

def confirmed_question(message: str, previous: Optional[Mapping[str, str]]) -> str:
    """The assistant's question a bare "yes" answers, or "".

    A yes to an offer ("Shall I draft an email to Pranjali?") confirms no
    fact, unless the offer is to save one.
    """
    if not previous or not _YES.match(_flat(message)) or len(tokens(message)) > 4:
        return ""
    asked = [s for s in sentences(str(previous.get("assistant") or ""))
             if s.rstrip("*_ )").endswith("?")]
    if not asked:
        return ""
    question = asked[-1]
    flat = _flat(question)
    if _OFFER.search(flat) and not _OFFER_TO_SAVE.search(flat):
        return ""
    return question


# ---------------------------------------------------------------------------
# Reading facts
# ---------------------------------------------------------------------------

def _resolve_field(name: Any) -> str:
    if not isinstance(name, str) or not name.strip():
        raise _Refuse(R_FORMAT)
    path = name.strip()
    if path not in reg.FIELDS and path.endswith("[]"):
        path = path[:-2]
    if path not in reg.FIELDS:
        path = re.sub(r"\[\d+\]", "[]", path)
    if path not in reg.FIELDS:
        target = (reg.resolve_alias(path, reg.ALIAS_STORED_PATH)
                  or (reg.resolve_alias(path, reg.ALIAS_FACT_KEY) if "." not in path else None))
        if not target:
            if any(reg.is_excluded_key(part.removesuffix("[]")) for part in path.split(".")):
                raise _Refuse(R_EXCLUDED)
            raise _Refuse(R_FIELD)
        path = target
    spec = reg.FIELDS[path]
    if spec.mirror_of:
        return spec.mirror_of
    if spec.status == reg.LEGACY:
        return spec.prefer or path
    if not spec.model_writable:
        raise _Refuse(R_PROTECTED)
    return path


def _scalar(spec: reg.FieldSpec, value: Any) -> Any:
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise _Refuse(R_VALUE)
    if isinstance(value, str):
        value = " ".join(value.split()).strip(" ,;")
        if not value or value.casefold() in {"null", "none", "unknown", "n/a"}:
            raise _Refuse(R_VALUE)
        if reg.excluded_rule_for_value(value):
            raise _Refuse(R_EXCLUDED)
        return value
    return value if reg.NUMBER in spec.types else str(value)


def _text_list(value: Any) -> List[str]:
    cleaned = []
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            item = str(item)
        if not isinstance(item, str):
            raise _Refuse(R_VALUE)
        item = " ".join(item.split()).strip(" ,;")
        if reg.excluded_rule_for_value(item):
            raise _Refuse(R_EXCLUDED)
        if item:
            cleaned.append(item)
    if not cleaned:
        raise _Refuse(R_VALUE)
    return cleaned


def identity_fields(section: str) -> Tuple[str, ...]:
    return updates._identity_fields(section)


def is_record_list(path: str) -> bool:
    return reg.FIELDS[path].item_types == (reg.OBJECT,)


_PROJECT_LEAD_IN = re.compile(
    r"^(?:i(?:'?m| am)\s+)?(?:currently\s+)?(?:working|worked|work)\s+on\s+(?:the\s+)?", re.I)


def _record(section: str, value: Any) -> Dict[str, Any]:
    """A record with registered keys and clean values."""
    identity = identity_fields(section)
    if isinstance(value, str) and len(identity) == 1:
        value = {identity[0]: value}
    if not isinstance(value, dict) or not value:
        raise _Refuse(R_VALUE)
    cleaned: Dict[str, Any] = {}
    for raw_key, raw in value.items():
        if raw in (None, "", [], {}):
            continue
        key = str(raw_key)
        path = f"{section}[].{key}"
        if path not in reg.FIELDS:
            target = reg.resolve_alias(path, reg.ALIAS_STORED_PATH)
            if not target:
                if reg.is_excluded_key(key):
                    continue  # keep the person, drop the phone number
                raise _Refuse(R_FIELD)
            path, key = target, reg.FIELDS[target].name
        spec = reg.FIELDS[path]
        cleaned[key] = (_text_list(raw) if reg.ARRAY in spec.types else _scalar(spec, raw))
    if section in reg.PROJECT_SECTIONS and isinstance(cleaned.get("project_name"), str):
        # A sentence instead of a name creates a second copy of the project.
        name = _PROJECT_LEAD_IN.sub("", cleaned["project_name"]).strip()
        head, _, rest = name.partition(", ")
        if rest and len(name.split()) > 4:
            name = head
            cleaned.setdefault("description", rest)
        cleaned["project_name"] = name or cleaned["project_name"]
    if not cleaned:
        raise _Refuse(R_VALUE)
    return cleaned


def _expand(raw: Any) -> List[Dict[str, Any]]:
    """One entry per field: splits a whole section and lists of records."""
    if not isinstance(raw, dict):
        raise _Refuse(R_FORMAT)
    name, value = raw.get("field", raw.get("path")), raw.get("value")
    if (isinstance(name, str) and name in reg.FIELDS
            and reg.FIELDS[name].types == (reg.OBJECT,)):
        if not isinstance(value, dict) or not value:
            raise _Refuse(R_FIELD)
        entries = []
        for key, nested in value.items():
            entries += _expand({**raw, "field": f"{name}.{key}", "value": nested})
        return entries
    if (isinstance(name, str) and isinstance(value, list) and value
            and name.removesuffix("[]") in reg.FIELDS
            and is_record_list(name.removesuffix("[]"))):
        return [{**raw, "field": name, "value": item} for item in value]
    return [{**raw, "field": name}]


def _read(raw: Dict[str, Any]) -> Fact:
    path = _resolve_field(raw.get("field"))
    intent = str(raw.get("intent") or STATE).strip().lower()
    if intent not in INTENTS:
        raise _Refuse(R_FORMAT)
    spec = reg.FIELDS[path]
    if spec.types == (reg.OBJECT,):
        raise _Refuse(R_FIELD)
    value, old = raw.get("value"), raw.get("old_value")
    if isinstance(old, list) and len(old) == 1:
        old = old[0]
    if isinstance(old, dict):
        old = next((str(v) for v in old.values() if isinstance(v, str)), None)
    old = str(old).strip() if isinstance(old, (str, int, float)) and str(old).strip() else None
    quote = raw.get("quote") if isinstance(raw.get("quote"), str) else ""
    item = None

    if spec.is_item_field:
        section = path.rsplit("[].", 1)[0]
        given = raw.get("item", raw.get("match"))
        if spec.identity and value and not given:
            path, value = section, {spec.name: value}
        else:
            if not given:
                raise _Refuse(R_FORMAT)
            record = _record(section, given)
            if any(key not in record for key in identity_fields(section)):
                raise _Refuse(R_FORMAT)
            if intent == WITHDRAW:
                item, value = record, None
            else:
                path, value = section, {**record, spec.name: value}
    if item is None and value in (None, "", [], {}):
        if intent != WITHDRAW:
            raise _Refuse(R_VALUE)
        value = {} if is_record_list(path) else None
        if is_record_list(path):
            raise _Refuse(R_VALUE)  # never withdraw a whole list of records
    elif item is None:
        spec = reg.FIELDS[path]
        if is_record_list(path):
            value = _record(path, value)
        elif reg.ARRAY in spec.types:
            value = _text_list(value)
        else:
            value = _scalar(spec, value)
    return Fact(path=path, value=value, intent=intent, old_value=old,
                quote=quote.strip(), item=item)


# ---------------------------------------------------------------------------
# Checking facts of the profile model
# ---------------------------------------------------------------------------

def _is_strict(path: str) -> bool:
    return reg.FIELDS[path].name in _STRICT_NAMES


def _supported(path: str, value: Any, message: str, quoted: bool) -> bool:
    if mentioned(value, message, strict=_is_strict(path)):
        return True
    return quoted and not _is_strict(path)


def _check_record(fact: Fact, message: str, context: str, quoted: bool) -> Fact:
    identity = identity_fields(fact.path)
    kept: Dict[str, Any] = {}
    for key, value in fact.value.items():
        path = f"{fact.path}[].{key}"
        if key in identity:
            # "It is on hold now": the record may be named one message earlier.
            if not (_supported(path, value, message, quoted)
                    or (quoted and mentioned(value, context))):
                raise _Refuse(R_UNSUPPORTED)
            kept[key] = value
        elif isinstance(value, list):
            found = [v for v in value if _supported(path, v, message, quoted)]
            if found:
                kept[key] = found
        elif _supported(path, value, message, quoted):
            kept[key] = value
    if fact.intent != WITHDRAW and not any(key in kept for key in identity):
        raise _Refuse(R_FORMAT)
    return replace(fact, value=kept)


def _check(fact: Fact, message: str, previous: Optional[Mapping[str, str]]) -> Fact:
    question = confirmed_question(message, previous)
    if question:
        # The statement the user confirmed is the assistant's question.
        if fact.intent == WITHDRAW:
            raise _Refuse(R_NO_WITHDRAWAL)
        texts = ([str(v) for v in fact.value.values() if isinstance(v, str)][:1]
                 if isinstance(fact.value, dict)
                 else [str(v) for v in fact.value] if isinstance(fact.value, list)
                 else [str(fact.value)])
        if not all(mentioned(text, question) for text in texts):
            raise _Refuse(R_UNSUPPORTED)
        return replace(fact, quote="")

    quoted = quote_matches(fact.quote, message)
    context = " ".join(str(v or "") for v in (previous or {}).values())

    if fact.intent == WITHDRAW:
        if not quoted and not (fact.value and not isinstance(fact.value, dict) and all(
                mentioned(v, message) for v in
                (fact.value if isinstance(fact.value, list) else [fact.value]))):
            raise _Refuse(R_UNSUPPORTED)
        if isinstance(fact.value, dict):
            fact = _check_record(fact, message, context, quoted)
        _check_sentences(fact, "", fact.quote if quoted else message)
        if not _WITHDRAWN.search(_flat(message)):
            raise _Refuse(R_NO_WITHDRAWAL)
        return replace(fact, erase=bool(_ERASED.search(_flat(message))))

    if isinstance(fact.value, dict):
        fact = _check_record(fact, message, context, quoted)
        main = next(str(fact.value[k]) for k in identity_fields(fact.path) if k in fact.value)
        _check_sentences(fact, main, message)
        return fact

    if isinstance(fact.value, list):
        kept, reason = [], R_UNSUPPORTED
        for value in fact.value:
            if fact.path in STATEMENT_LISTS and _PERSONAL.search(_flat(value)):
                reason = R_PERSONAL
                continue
            if not _supported(fact.path, value, message, quoted):
                continue
            try:
                _check_sentences(fact, value, message)
            except _Refuse as exc:
                reason = exc.reason
                continue
            kept.append(value)
        if not kept:
            raise _Refuse(reason)
        return replace(fact, value=kept)

    if not _supported(fact.path, fact.value, message, quoted):
        raise _Refuse(R_UNSUPPORTED)
    _check_sentences(fact, str(fact.value), message)
    if fact.path == "profile.company":
        fact = replace(fact, new_job=_is_new_job(fact, message))
    if len(message) > LONG_MESSAGE_CHARS and not (
            quoted and _FIRST_PERSON.search(_flat(fact.quote))):
        fact = replace(fact, can_replace=False)
    return fact


def _is_new_job(fact: Fact, message: str) -> bool:
    if fact.intent == CORRECTION:
        return False
    return fact.intent == CHANGE or bool(_NEW_JOB.search(_flat(message)))


def read_model_facts(
    raw_facts: Sequence[Any], message: str, previous: Optional[Mapping[str, str]] = None,
) -> Tuple[List[Fact], List[Refusal]]:
    """Checked facts of the profile model, and the refused ones with reasons."""
    good: List[Fact] = []
    bad: List[Refusal] = []
    for raw in list(raw_facts)[:MAX_FACTS]:
        try:
            entries = _expand(raw)
        except _Refuse as exc:
            bad.append(Refusal(_path_of(raw), exc.reason, raw))
            continue
        for entry in entries:
            try:
                fact = _check(_read(entry), message, previous)
            except _Refuse as exc:
                bad.append(Refusal(_path_of(entry), exc.reason, entry))
                continue
            if fact not in good:
                good.append(fact)
    return good, bad


def _path_of(raw: Any) -> str:
    """Field name safe to log: a registered path, or "?"."""
    if isinstance(raw, dict):
        try:
            return _resolve_field(raw.get("field", raw.get("path")))
        except _Refuse:
            pass
    return "?"


# ---------------------------------------------------------------------------
# Extracted facts (second source)
# ---------------------------------------------------------------------------

def read_extracted_facts(
    profile_facts: Sequence[Any], message: str,
) -> Tuple[List[Fact], List[Refusal]]:
    """Checked facts from the memory extraction ({"key", "value", "category"}).

    They fill empty fields. A stored value is replaced only when the user's
    sentence names the field ("my manager is ...") in the first person.
    """
    good: List[Fact] = []
    bad: List[Refusal] = []
    for raw in list(profile_facts or [])[:MAX_FACTS]:
        path = "?"
        try:
            if not isinstance(raw, dict):
                raise _Refuse(R_FORMAT)
            key = str(raw.get("key") or "").strip().casefold()
            target = (reg.resolve_alias(key, reg.ALIAS_FACT_KEY)
                      or reg.resolve_alias(key, reg.ALIAS_FACT_KEY_PREFIX))
            if not target:
                raise _Refuse(R_EXCLUDED if reg.is_excluded_key(key) else R_FIELD)
            path = target
            if reg.FIELDS[target].status == reg.LEGACY:
                raise _Refuse(R_FIELD)
            fact = replace(_read({"field": target, "value": raw.get("value")}),
                           source=EXTRACTED)
            path = fact.path
            good.append(_check_extracted(fact, message))
        except _Refuse as exc:
            bad.append(Refusal(path, exc.reason))
    return good, bad


def _check_extracted(fact: Fact, message: str) -> Fact:
    values = (list(fact.value.values()) if isinstance(fact.value, dict)
              else fact.value if isinstance(fact.value, list) else [fact.value])
    if not all(mentioned(v, message, strict=_is_strict(fact.path)) for v in values):
        raise _Refuse(R_UNSUPPORTED)
    text = str(values[0])
    if fact.path in STATEMENT_LISTS and _PERSONAL.search(_flat(text)):
        raise _Refuse(R_PERSONAL)
    _check_sentences(fact, text, message)
    relevant = [_flat(s) for s in _relevant(text, "", message)]
    if fact.path in reg.PROJECT_SECTIONS and any(_ENDED.search(s) for s in relevant):
        raise _Refuse(R_PAST)
    if fact.path == "profile.company":
        fact = replace(fact, new_job=_is_new_job(fact, message))
    return replace(fact, can_replace=_extracted_may_replace(fact.path, text, message))


def _extracted_may_replace(path: str, value: str, message: str) -> bool:
    cue = _CUES.get(path)
    flat = _flat(message)
    if cue is None or len(message) > LONG_MESSAGE_CHARS or not cue.search(flat):
        return False
    if _OTHERS_MANAGER.search(plain(message)):
        return False
    if path == "profile.designation":
        # "On Apex I'm the tech lead" is a role on a project, not the job title.
        if any(_ON_A_PROJECT.search(_flat(s)) for s in _relevant(value, "", message)):
            return False
    return bool(_FIRST_PERSON.search(flat)
                or re.match(r"(?:the )?(?:new|current|updated|reporting) ", flat))

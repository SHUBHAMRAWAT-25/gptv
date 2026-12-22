"""Prompts and text patterns used by MemoryManager.

Moved out of manager.py unchanged; manager.py re-imports every name here.
"""

import re

# Cheap pre-filter for greeting/acknowledgement-only turns - skips the
# extraction LLM call entirely for trivial chatter (reduces LLM/embedding
# overhead; these turns carry no durable facts or topic worth remembering).
_TRIVIAL_TURN_PATTERN = re.compile(
    r"^(hi|hello|hey|hiya|yo|thanks|thank you|thanks a lot|ty|ok|okay|k|"
    r"cool|nice|bye|goodbye|see ya|yes|no|yep|nope|sure|great|awesome|"
    r"got it|noted|perfect|good morning|good evening|good night|welcome)"
    r"[\s!.,]*$",
    re.IGNORECASE,
)

_EXTRACTION_SYSTEM_PROMPT = (
    "You are a JSON extractor. Output ONE JSON object only. "
    "No thinking, no markdown, no prose before or after the JSON.\n\n"
    "Input has 'User:' (human) and 'Assistant:' (AI). Extract ONLY from User text.\n"
    "Return exactly:\n"
    '{"profile_facts":[{"key":"...","value":"...","category":"..."}],'
    '"episodic_summary":"..."|null,"topic":"..."|null}\n\n'
    "profile_facts: atomic snake_case keys, one fact per object. Preferred keys: "
    "full_name, role, title, company, location, department, team, "
    "manager_name, manager_role, teammate_<firstname>, project_<slug>, date_of_birth.\n"
    "Categories (exact): personal_details, projects, tech_stack, interests, "
    "preferences, expertise_areas, work_style, work_contacts, other.\n"
    "If User says 'my manager/reporting manager is X' -> manager_name=X (work_contacts).\n"
    "If User says 'I work in/at COMPANY as ROLE' -> company + role.\n"
    "Skip greetings, OTPs, passwords, Aadhaar/PAN, assistant-invented names.\n"
    "If nothing durable, return "
    '{"profile_facts":[],"episodic_summary":null,"topic":null}.\n'
    "Example: "
    '{"profile_facts":[{"key":"full_name","value":"Sandip","category":"personal_details"},'
    '{"key":"manager_name","value":"Hemang Gor","category":"work_contacts"}],'
    '"episodic_summary":"User introduced themselves and named their manager",'
    '"topic":"introduction"}'
)

# The model writes only the text for the new messages; the code appends it
# to the stored summary, which is kept word for word. Asked to rewrite the
# whole summary, the local model dropped earlier topics (an introduction
# was lost once the conversation moved on to another subject).
_CONVERSATION_SUMMARY_PROMPT = (
    "You maintain the running summary of one conversation between a user and "
    "an assistant. You get the current summary (it may be empty) and the "
    "messages added since it was written. Write ONLY the text that continues "
    "the summary with these new messages. The current summary is kept as it "
    "is and your text is appended after it: do not repeat or rewrite it.\n"
    "Rules:\n"
    "- Keep every fact in the current summary by not touching it; use it only "
    "as context (names, what 'it' refers to).\n"
    "- Cover what is new: what the user asked, stated, decided or requested, "
    "and the key facts, figures, names, recommendations and conclusions in "
    "the assistant's answers. If a new message corrects an earlier fact, "
    "state the correction.\n"
    "- Use only information from the messages. Do not invent, generalize or "
    "add advice.\n"
    "- Plain prose in the third person ('The user ...'), in the order the "
    "topics came up. No headings, lists or markdown.\n"
    "- At most {limit} characters. Drop greetings and small talk, not facts.\n"
    "Return only the new text."
)

_CONVERSATION_SUMMARY_SHORTEN_PROMPT = (
    "Shorten this conversation summary to at most {limit} characters. Keep "
    "every fact, name, figure and decision; remove repetition and filler. "
    "Plain prose, no markdown. Return only the summary text."
)

_CONSOLIDATION_SYSTEM_PROMPT = (
    "Output ONE JSON object only. No thinking, no markdown, no prose.\n"
    "Transcript lines are labeled user/assistant. Extract ONLY from user lines.\n"
    "Return: "
    '{"profile_facts":[{"key":"...","value":"...","category":"..."}],'
    '"episodic_summary":"..."|null,"topic":"..."|null}\n'
    "Use atomic keys: full_name, role, company, location, manager_name, "
    "manager_role, teammate_<name>, project_<slug>. "
    "Categories: personal_details, projects, tech_stack, interests, "
    "preferences, expertise_areas, work_style, work_contacts, other. "
    "Always provide a non-empty episodic_summary describing the conversation, "
    "even for greetings or when there are no durable personal facts. "
    "If there are no durable facts, return an empty profile_facts list."
)

# Heuristic patterns for durable personal/work facts when the LLM returns
# prose/thinking instead of JSON (common with some chat models).
_NAME_PATTERNS = (
    re.compile(r"\bmy\s+name\s+is\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,3})", re.I),
    re.compile(r"\bi\s+am\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,2})(?=\s*[,.]|\s+and\s|\s+i\s|\s+work\b)", re.I),
)
_MANAGER_PATTERNS = (
    re.compile(
        r"\b(?:my\s+)?(?:reporting\s+)?manager\s+is\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,3})",
        re.I,
    ),
    re.compile(
        r"\bi\s+report\s+to\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,3})",
        re.I,
    ),
    re.compile(
        r"\b(?:my\s+)?boss\s+is\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,3})",
        re.I,
    ),
)
_MANAGER_ROLE_PATTERN = re.compile(
    r"\b(?:manager|boss)\s+is\s+[A-Za-z][A-Za-z.\-'\s]{1,40}?,\s*who\s+is\s+(?:a\s+|an\s+|the\s+)?"
    r"([A-Za-z][A-Za-z\s\-]+?)(?=\s*,|\s+we\b|\s+and\b|\.|$)",
    re.I,
)
_ROLE_COMPANY_PATTERNS = (
    re.compile(
        r"\bi\s+work\s+(?:in|at|for)\s+([A-Za-z0-9][A-Za-z0-9 &\-.]{1,40}?)\s+as\s+(?:a\s+|an\s+|the\s+)?"
        r"([A-Za-z][A-Za-z\s\-]{1,40}?)(?=\s*,|\s+located|\s+and\b|\.|$)",
        re.I,
    ),
)
_LOCATION_PATTERN = re.compile(
    r"\blocated\s+in\s+([A-Za-z0-9][A-Za-z0-9 ,.\-]{1,60}?)(?=\s+and\s+my|\s*,\s*my|\.|$)",
    re.I,
)
_TEAM_PATTERN = re.compile(
    r"\bwe\s+are\s+(?:the\s+)?([A-Za-z0-9][A-Za-z0-9 &\-]{1,40}?)\s*[Tt]eam\b",
    re.I,
)
_TEAMMATES_PATTERN = re.compile(
    r"\bworking\s+with\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,2})"
    r"(?:\s+and\s+([A-Za-z][A-Za-z.\-']+(?:\s+[A-Za-z][A-Za-z.\-']+){0,2}))?",
    re.I,
)
_DOB_PATTERN = re.compile(
    r"\b(?:my\s+)?dob\s+is\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
    re.I,
)
_PROJECT_PATTERN = re.compile(
    r"\bon\s+([A-Za-z0-9][A-Za-z0-9 &\-]{1,40}?)\s+[Pp]rojects?\b",
    re.I,
)

# Small stdlib-only stopword list for the hybrid lexical/vector reranker -
# deliberately not a full NLP stopword corpus, just enough to keep the
# keyword-overlap signal from being dominated by function words. No new
# dependency (no nltk/spacy) - this only reranks the small candidate set
# Qdrant already returned, it is not a standalone lexical index.
_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "but", "if", "then", "so", "of", "to",
    "in", "on", "at", "for", "with", "by", "is", "are", "was", "were",
    "be", "been", "being", "this", "that", "these", "those", "it", "its",
    "i", "you", "he", "she", "we", "they", "my", "your", "his", "her",
    "our", "their", "me", "him", "us", "them", "do", "does", "did",
    "have", "has", "had", "can", "could", "will", "would", "should",
    "may", "might", "not", "no", "yes", "as", "from", "about", "into",
    "up", "down", "out", "over", "under", "again", "further", "than",
    "too", "very", "just", "please", "help", "want", "need", "like",
})
_WORD_PATTERN = re.compile(r"[a-z0-9]+")

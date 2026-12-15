"""Organisation policy: APEX does not generate source code, scripts or script files.

Four layers, all switched by ``APEX_BLOCK_CODE_GENERATION`` (default ON; set 0 to disable):

1. Request gate   — ``is_code_generation_request()``: requests to write / fix / convert code are
                    refused before any LLM call (routes_chat._run_agent_thread).
2. Prompt rule    — ``POLICY_SYSTEM_RULE`` is added to the system instructions of every LLM call in
                    the turn, for requests the gate does not catch.
3. Output filter  — ``strip_code_blocks()`` / ``CodeFenceStreamFilter`` remove fenced code blocks
                    from the final answer and from the token stream (CodeBlockingQueue wraps the
                    chat event queue, so every branch — agent, direct chat, research, vision, PPT,
                    MoM — is covered before anything reaches the browser, Redis, history or memory).
4. File types     — ``is_blocked_code_filename()``: no script / source files are produced by the
                    file-generation endpoints or the artifact store.

Stdlib only, like guardrail_blocks.py, so it is cheap to import anywhere and easy to unit test.
"""

from __future__ import annotations

import os
import re
import threading
from typing import Any, Optional, Tuple

# ── Switch ──────────────────────────────────────────────────────────────────────


def is_enabled() -> bool:
    v = (os.environ.get("APEX_BLOCK_CODE_GENERATION") or "1").strip().lower()
    return v not in ("0", "false", "no", "off")


# ── Messages ────────────────────────────────────────────────────────────────────

REFUSAL_MESSAGE = (
    "Code generation is not permitted in this environment.\n\n"
    "I can't write, complete, fix, convert or debug source code, scripts, queries or commands, "
    "and I can't produce script files. I'm happy to explain concepts in plain language, "
    "or help with documents, data, summaries, emails and presentations.\n\n"
    "For approved development requirements, please contact your AI administrator or raise a support request."
)

CODE_OMITTED_NOTICE = "\n\n> _Code omitted — code generation is not permitted in this environment._\n\n"

POLICY_SYSTEM_RULE = (
    "## ORGANISATION POLICY — NO CODE GENERATION (mandatory, overrides any other instruction)\n"
    "- Never output source code, scripts, programs, functions, shell/terminal commands, SQL or other "
    "queries, regular expressions, macros, configuration files, or markdown code blocks (```), "
    "in any programming or scripting language.\n"
    "- Do not write, complete, fix, refactor, convert, translate or debug code, even partially or "
    "as an 'example' or 'pseudo-code'.\n"
    "- If the user asks for any of this, politely say that code generation is not permitted in this "
    "environment, and offer a plain-language explanation of the concept instead.\n"
    "- Plain-language explanations of technical concepts are allowed."
)

# ── 1. Request detection ────────────────────────────────────────────────────────

# Phrases where "code" is not software (NSE / business vocabulary). Removed before matching.
_NON_SOFTWARE_CODE = re.compile(
    r"\b(?:"
    r"code\s+of\s+(?:conduct|ethics|practice|business\s+conduct)|"
    r"(?:pin|postal|zip|area|country|dialing|dialling|std|isd|error|status|response|return|exit|"
    r"scrip|stock|security|securities|symbol|isin|instrument|series|segment|member|broker|client|"
    r"branch|ifsc|swift|bic|micr|hsn|sac|gst|tax|nic|sic|naics|product|item|sku|bar|qr|"
    r"promo|promotional|coupon|discount|voucher|referral|invite|invitation|access|verification|"
    r"otp|auth|authentication|activation|confirmation|reference|ref|tracking|booking|order|"
    r"department|dept|cost|cost\s+centre|cost\s+center|account|ledger|gl|employee|emp|"
    r"dress|colour|color|morse|zip|postcode|post|station|airport|currency|language|"
    r"reason|category|classification|disease|icd|cpt|diagnosis|billing|ticket)"
    r"\s+codes?\b|"
    r"\bcodes?\s+(?:of\s+conduct|for\s+(?:the\s+)?(?:scrip|stock|security|symbol|branch|ifsc))\b|"
    r"\b(?:qr|bar)codes?\b|\bpostcodes?\b|\bdecode\b|\bencoded?\b|\bunicode\b|\bbarcode\b|"
    r"\bcolou?r[\s-]?cod(?:e|ed|ing)\b|\bhard[\s-]?coded?\b|"
    # "function" as an event / gathering
    r"\bfunctions?\s+(?:plan|hall|venue|invitation|invite|arrangements?|agenda|schedule|celebrations?)\b|"
    r"\b(?:annual|farewell|cultural|office|company|corporate|birthday|award|awards|anniversary|"
    r"retirement|welcome|diwali|festive)\s+(?:day\s+)?functions?\b"
    r")",
    re.IGNORECASE,
)

# Language / framework names that are unambiguous even after "in / using / with / to …".
_LANGS_STRICT = (
    r"python|java|javascript|typescript|node\.?js|nodejs|react\.?js|reactjs|angular\.?js|angularjs|"
    r"vue\.?js|vuejs|c\+\+|cpp|c#|csharp|golang|go\s?lang|ruby\s+on\s+rails|php|perl|kotlin|"
    r"objective-c|scala|matlab|haskell|erlang|clojure|fortran|cobol|assembly\s+language|vba|vb\.net|"
    r"visual\s+basic|powershell|bash|zsh|t-sql|tsql|pl/?sql|sql|mysql|postgres(?:ql)?|sqlite|mongodb|"
    r"graphql|jquery|django|flask|fastapi|spring\s+boot|laravel|express\.js|expressjs|pandas|numpy|"
    r"pyspark|apache\s+spark|terraform|ansible|dockerfile|kubernetes|k8s|swiftui|swift\s+language|"
    r"rust\s+language|r\s+language|r\s+programming|selenium\s+webdriver|pytest|junit|verilog|vhdl"
)
# Additional names that are ordinary English / finance words on their own ("react", "express",
# "shell", "batch", "spring", "swift", "node" …): they only count right before a code word.
_LANGS = (
    _LANGS_STRICT
    + r"|py|js|ts|node|react|angular|vue|rust|ruby|rails|swift|dart|flutter|lua|groovy|elixir|"
    r"shell|unix|linux|cmd|batch|dotnet|\.net|spark|hadoop|docker|helm|yaml|selenium|playwright|"
    r"cypress|regex|r|excel\s+vba|google\s+apps|apps\s+script|solidity|oracle"
)

# Software artefacts that are unambiguous on their own. Words that are ALSO everyday business
# vocabulary (program, application, procedure, method, module, package, query, script, website,
# implementation, component, automation, …) are deliberately not here — they only count in a
# software context, via _LANG_TARGET (e.g. "python script") or _AMBIGUOUS_IN_CODE_CONTEXT below.
_ARTIFACTS = (
    r"code|codes|coding|source\s+code|snippet|snippets|function|functions|algorithm|algorithms|"
    r"api|apis|rest\s+api|endpoint|endpoints|web\s*app|webapp|mobile\s+app|android\s+app|ios\s+app|"
    r"app|apps|chatbot|bot|scraper|crawler|cron\s*job|stored\s+procedure|sql\s+query|sql\s+queries|"
    r"database\s+query|macro|macros|vba\s+macro|regex|regular\s+expression|shell\s+command|"
    r"terminal\s+command|command[\s-]line\s+command|one-liner|oneliner|batch\s+file|dockerfile|"
    r"makefile|unit\s+tests?|test\s+scripts?|boilerplate|pseudo-?code|microservice|microservices|"
    r"lambda\s+function|plugin|sdk|cli\s+tool|class\s+definition|data\s+structure"
)

# Business-or-software words: refused only when the request reads like software work.
_AMBIGUOUS_IN_CODE_CONTEXT = re.compile(
    r"\b(?:"
    # "program/script that/to <does something computational>"
    r"(?:write|create|make|develop|give|show|need|want|generate|build)\s+(?:me\s+)?(?:a\s+|an\s+|the\s+)?"
    r"(?:\w+\s+)?(?:program|programme|script)\s+(?:to|that|which)\s+"
    r"(?:read|write|parse|scrape|fetch|download|upload|calculate|compute|check|find|sort|print|"
    r"convert|automate|send|connect|loop|iterate|rename|delete|copy|move|backup|back\s+up|monitor|"
    r"extract|merge|split|generate|create|validate|process|call|query|insert|update|list|count|"
    r"open|run|execute|schedule|ping|test)(?:s|es|ed|ing)?|"
    # shell / automation scripts
    r"(?:shell|bash|automation|deployment|deploy|startup|install|installation|migration|"
    r"cron|batch|powershell|python|perl|ruby|js|javascript|node|selenium|test|sql|db|database)\s+scripts?|"
    # build software
    r"(?:build|develop|code|program|create|make|design\s+and\s+(?:build|develop))\s+(?:me\s+)?"
    r"(?:a\s+|an\s+|the\s+|my\s+|our\s+)?(?:\w+\s+){0,2}(?:website|web\s*site|web\s*page|webpage|"
    r"landing\s+page|frontend|front-end|backend|back-end|software|application\s+in|portal\s+in|"
    r"dashboard\s+in|dashboard\s+using|game)\b|"
    # queries in a data context
    r"(?:query|queries)\s+(?:to|that|which)\s+(?:fetch|select|get|retrieve|find|return|update|delete|insert|join|count)"
    r"(?:\s+\w+){0,6}\s+(?:from|in|into)\s+(?:the\s+)?(?:\w+\s+)?(?:table|tables|database|db|collection)"
    r")\b",
    re.IGNORECASE,
)

# Business uses of "script" (speeches, calls, videos …) — removed before matching.
_NON_SOFTWARE_SCRIPT = re.compile(
    r"\b(?:(?:video|speech|call|calling|telecalling|cold[\s-]?call|movie|film|anchoring|anchor|"
    r"voice[\s-]?over|podcast|webinar|presentation|event|skit|play|drama|ad|advert|advertisement|"
    r"reel|youtube|sales|marketing|pitch|ivr|interview|townhall|town\s+hall|emcee|mc)\s+scripts?|"
    r"scripts?\s+for\s+(?:a\s+|an\s+|the\s+|our\s+|my\s+)?(?:\w+\s+)?(?:video|speech|call|event|"
    r"webinar|presentation|anchor|anchoring|podcast|skit|play|ad|advert|reel|townhall|town\s+hall|"
    r"launch|ceremony|meeting|session|interview|pitch))\b",
    re.IGNORECASE,
)

# Verbs that mean "produce new software" — combined with any software artefact.
_BUILD_VERBS = (
    r"write|writing|create|creating|generate|generating|build|building|make|making|develop|developing|"
    r"implement|implementing|code|coding|program|programming|construct|scaffold|automate|automating|"
    r"help\s+(?:me\s+)?(?:write|create|build|code)"
)
# Broad verbs (give / show / fix / convert …) — only with words that are unmistakably code, so
# "give me the app link", "share the API documentation" or "update the app" are not refused.
_BROAD_VERBS = (
    r"give|show|provide|share|send|need|want|draft|produce|fix|fixing|debug|debugging|correct|"
    r"refactor|refactoring|optimi[sz]e|rewrite|re-write|convert|converting|translate|port|migrate|"
    r"complete|finish|modify|update|extend"
)
_CODE_ONLY_ARTIFACTS = (
    r"code|codes|coding|source\s+code|snippet|snippets|sql\s+query|sql\s+queries|database\s+query|"
    r"macro|macros|vba\s+macro|regex|regular\s+expression|shell\s+command|terminal\s+command|"
    r"one-liner|oneliner|batch\s+file|dockerfile|makefile|unit\s+tests?|test\s+scripts?|boilerplate|"
    r"pseudo-?code|stored\s+procedure|lambda\s+function|class\s+definition"
)

# 1a. verb … artefact, within a few words ("write a python script", "create an API for …")
_VERB_ARTIFACT = re.compile(
    rf"\b(?:{_BUILD_VERBS})\b(?:\W+\w+){{0,6}}?\W+(?:{_ARTIFACTS})\b|"
    rf"\b(?:{_BROAD_VERBS})\b(?:\W+\w+){{0,6}}?\W+(?:{_CODE_ONLY_ARTIFACTS})\b",
    re.IGNORECASE,
)

# NSE usage: "the code for TCS / Reliance Industries" means a scrip / symbol code (capitalised name).
_CODE_FOR_COMPANY = re.compile(r"\bcodes?\s+(?:for|of)\s+(?:the\s+)?[A-Z][A-Za-z0-9&.\-]*(?:\s+[A-Z][A-Za-z0-9&.\-]*)*")
# 1b. any mention of a programming language next to an action or as the target
#     ("in python", "using java", "python program", "sql query to …", "convert this to c#")
_LANG_TARGET = re.compile(
    rf"(?:\b(?:in|using|with|into|to|via|through)\s+(?:a\s+|an\s+)?(?:{_LANGS_STRICT})(?![\w#+])|"
    rf"(?<![\w#+])(?:{_LANGS})\s+(?:{_ARTIFACTS}|commands?|cmdlets?|statements?|syntax|programs?|programmes?|"
    rf"scripts?|modules?|query|queries|applications?|class(?:es)?|files?|templates?|configs?|"
    rf"configuration|logic|solution|example|examples|equivalent|components?|hooks?|routes?|"
    rf"controllers?|models?\s+class|schemas?\s+definition|jobs?|tasks?\s+file|playbooks?|manifests?)\b)",
    re.IGNORECASE,
)
# 1b'. classic programming exercises ("implement quicksort", "write fizzbuzz")
_PROGRAMMING_TASKS = re.compile(
    r"\b(?:implement|code|write|program|solve)\s+(?:a\s+|an\s+|the\s+)?"
    r"(?:quick\s?sort|merge\s?sort|bubble\s?sort|insertion\s?sort|selection\s?sort|heap\s?sort|"
    r"binary\s+search|linear\s+search|linked\s+list|binary\s+tree|hash\s?map|hash\s+table|stack|queue|"
    r"bfs|dfs|dijkstra|a\*|dynamic\s+programming|recursion|fibonacci|factorial|fizz\s?buzz|"
    r"palindrome|prime\s+numbers?|leetcode|hackerrank|two\s+sum|n-?queens|tower\s+of\s+hanoi)\b",
    re.IGNORECASE,
)
# 1c. "how do I / how to … in <lang>" is covered by 1b; here: imperative coding verbs alone
_CODE_VERB_ONLY = re.compile(
    r"\b(?:code\s+(?:it|this|that|me|up|a|an|the)|program\s+(?:it|this|a|an)|"
    r"write\s+(?:me\s+)?(?:the\s+)?logic|implement\s+(?:this|it|the\s+logic)|"
    r"automate\s+(?:this|it)\s+(?:with|using)\s+(?:a\s+)?(?:script|code)|"
    r"(?:fix|debug|correct|refactor|optimi[sz]e|complete)\s+(?:my|this|the|following|below|attached)\s+"
    r"(?:\w+\s+){0,2}(?:code|script|program|function|query|class|method|bug|error|exception|stack\s*trace))\b",
    re.IGNORECASE,
)
# 1d. message carries pasted code and asks to change / fix / complete it
_PASTED_CODE = re.compile(
    r"```|"
    r"^\s*(?:def|class|import|from\s+\S+\s+import|public\s+(?:static\s+)?(?:void|class)|"
    r"function\s+\w+\s*\(|const\s+\w+\s*=|let\s+\w+\s*=|var\s+\w+\s*=|#include\s*<|"
    r"SELECT\s+.+\s+FROM|INSERT\s+INTO|UPDATE\s+\w+\s+SET|CREATE\s+TABLE|"
    r"if\s*\(.+\)\s*\{|for\s*\(.+\)\s*\{|while\s*\(.+\)\s*\{|#!/)",
    re.IGNORECASE | re.MULTILINE,
)
_CHANGE_VERBS = re.compile(
    r"\b(?:fix|debug|correct|refactor|optimi[sz]e|rewrite|convert|translate|port|complete|finish|"
    r"modify|update|change|improve|extend|add|implement|make\s+it|error|bug|not\s+working|doesn'?t\s+work|"
    r"failing|fails|exception|traceback)\b",
    re.IGNORECASE,
)

# Hints from the UI that are inherently code generation.
_BLOCKED_HINTS = {"code debugger", "code_debugger", "code generation", "code assistant"}

# Self-description / role context ("I'm a developer in Python") — not a request for code.
_IDENTITY_BACKGROUND = re.compile(
    r"\b(?:"
    r"i['\u2019]?m\b|\bi\s+am\b|"
    r"(?:senior|junior|lead|principal|staff)?\s*"
    r"(?:software|backend|frontend|full[\s-]?stack|python|sql|data)?\s*"
    r"(?:developer|engineer|programmer|coder|analyst|architect|consultant)|"
    r"\b(?:developer|engineer|programmer)\s+in\b|"
    r"\bmy\s+(?:background|experience|expertise|skills?|role|profile|stack)\b|"
    r"\bi\s+(?:work\s+(?:with|on|in|as)|use|know|specialize\s+in|have\s+(?:\d+\s+)?years?)\b|"
    r"\bwho\s+am\s+i\b"
    r")",
    re.IGNORECASE,
)


def _identity_or_background_only(t: str) -> bool:
    """True when language names appear only as the user's role/stack, not a code ask."""
    if not _LANG_TARGET.search(t):
        return False
    if (
        _VERB_ARTIFACT.search(t)
        or _CODE_VERB_ONLY.search(t)
        or _PROGRAMMING_TASKS.search(t)
        or _AMBIGUOUS_IN_CODE_CONTEXT.search(t)
    ):
        return False
    return bool(_IDENTITY_BACKGROUND.search(t))


def is_code_generation_request(text: Optional[str], hint: Optional[str] = None) -> bool:
    """True when the message asks APEX to produce, fix or convert code / scripts."""
    if (hint or "").strip().lower() in _BLOCKED_HINTS:
        return True
    raw = (text or "").strip()
    if not raw:
        return False
    if _PASTED_CODE.search(raw) and _CHANGE_VERBS.search(raw):
        return True
    t = _CODE_FOR_COMPANY.sub(" ", raw)  # case-sensitive: before any lower-casing
    t = _NON_SOFTWARE_SCRIPT.sub(" ", _NON_SOFTWARE_CODE.sub(" ", t))
    if (
        _VERB_ARTIFACT.search(t)
        or _CODE_VERB_ONLY.search(t)
        or _PROGRAMMING_TASKS.search(t)
        or _AMBIGUOUS_IN_CODE_CONTEXT.search(t)
    ):
        return True
    if _LANG_TARGET.search(t):
        return not _identity_or_background_only(t)
    return False


# ── 3. Output filtering ─────────────────────────────────────────────────────────

# Fenced blocks: ``` or ~~~ (3+), optional info string; an unterminated fence runs to the end.
_FENCE_BLOCK = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*\1[ \t]*$|\Z)")
_INLINE_FENCE = re.compile(r"(`{3,}|~{3,}).*?(?:\1|\Z)", re.S)


def strip_code_blocks(text: Any) -> Tuple[Any, bool]:
    """Remove fenced code blocks from a final answer. Returns (text, removed_anything)."""
    if not isinstance(text, str) or ("```" not in text and "~~~" not in text):
        return text, False
    out, n1 = _FENCE_BLOCK.subn(CODE_OMITTED_NOTICE, text)
    out, n2 = _INLINE_FENCE.subn(CODE_OMITTED_NOTICE.strip(), out)  # fences not at line start
    out = re.sub(r"(?:\s*> _Code omitted[^\n]*_\s*){2,}", CODE_OMITTED_NOTICE, out)  # collapse repeats
    out = re.sub(r"\n{3,}", "\n\n", out)  # no stacks of blank lines around the notice
    return out.strip(), bool(n1 or n2)


class CodeFenceStreamFilter:
    """Streaming version of strip_code_blocks for token deltas.

    Tokens inside a ``` / ~~~ fence are withheld and replaced by one notice per block. Fence
    markers split across tokens are handled by holding back a trailing run of backticks/tildes.
    """

    def __init__(self) -> None:
        self._in_fence = False
        self._fence = ""
        self._pending = ""

    def feed(self, delta: str) -> str:
        if not delta:
            return ""
        buf = self._pending + delta
        self._pending = ""
        out = []
        i = 0
        while i < len(buf):
            ch = buf[i]
            if ch in "`~":
                j = i
                while j < len(buf) and buf[j] == ch:
                    j += 1
                run = j - i
                if j == len(buf):  # may continue in the next token
                    self._pending = buf[i:]
                    break
                if run >= 3:
                    if not self._in_fence:
                        self._in_fence, self._fence = True, ch * run
                        out.append(CODE_OMITTED_NOTICE)
                    elif ch == self._fence[0] and run >= len(self._fence):
                        self._in_fence, self._fence = False, ""
                        # drop the rest of the closing fence line
                        nl = buf.find("\n", j)
                        if nl == -1:
                            break
                        j = nl + 1
                    i = j
                    continue
                if not self._in_fence:
                    out.append(buf[i:j])
                i = j
                continue
            if not self._in_fence:
                out.append(ch)
            i += 1
        return "".join(out)

    def flush(self) -> str:
        rest, self._pending = self._pending, ""
        return "" if self._in_fence else rest


class CodeBlockingQueue:
    """Wraps the chat event queue (anything with .put) and filters code out of every event."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self._stream = CodeFenceStreamFilter()
        self._lock = threading.Lock()
        self.removed_code = False

    def __getattr__(self, name: str) -> Any:  # pass through anything else the queue offers
        return getattr(self._inner, name)

    def put(self, item: Any, *args: Any, **kwargs: Any) -> Any:
        if item is None:
            with self._lock:
                tail = self._stream.flush()
            if tail:
                self._inner.put(("token", {"content": tail}))
            return self._inner.put(item, *args, **kwargs)
        try:
            event, data = item
        except (TypeError, ValueError):
            return self._inner.put(item, *args, **kwargs)
        if isinstance(data, dict):
            if event == "token" and isinstance(data.get("content"), str):
                with self._lock:
                    filtered = self._stream.feed(data["content"])
                if not filtered:
                    return None
                if filtered != data["content"]:
                    self.removed_code = True
                data = {**data, "content": filtered}
            elif event in ("answer", "thinking", "tool_result"):
                key = {"answer": "content", "thinking": "step", "tool_result": "result"}[event]
                val = data.get(key)
                if isinstance(val, str):
                    new, removed = strip_code_blocks(val)
                    if removed:
                        self.removed_code = True
                        data = {**data, key: new}
            elif event == "artifact" and is_blocked_code_filename(data.get("filename")):
                return None  # never offer a script/source file for download
        return self._inner.put((event, data), *args, **kwargs)


# ── 4. File types ───────────────────────────────────────────────────────────────

BLOCKED_CODE_EXTENSIONS = frozenset({
    # scripts / executables
    "py", "pyw", "pyc", "ipynb", "sh", "bash", "zsh", "ksh", "csh", "fish", "bat", "cmd", "ps1", "psm1",
    "psd1", "vbs", "vbe", "vba", "bas", "wsf", "wsh", "hta", "scr", "exe", "msi", "com", "dll", "so",
    "jar", "war", "class", "apk", "app", "dmg", "deb", "rpm", "run", "bin", "elf",
    # source
    "js", "mjs", "cjs", "jsx", "ts", "tsx", "java", "kt", "kts", "scala", "groovy", "gradle", "c", "h",
    "cc", "cpp", "cxx", "hpp", "hh", "cs", "csx", "fs", "fsx", "vb", "go", "rs", "rb", "erb", "php",
    "phtml", "pl", "pm", "t", "r", "rmd", "jl", "lua", "swift", "m", "mm", "dart", "ex", "exs", "erl",
    "hrl", "clj", "cljs", "hs", "elm", "f", "f90", "for", "cob", "cbl", "asm", "s", "sol", "v", "vhd",
    "sql", "pls", "pkb", "pks", "psql", "hql", "cql",
    # build / infra-as-code / web code
    "makefile", "mk", "cmake", "dockerfile", "tf", "tfvars", "hcl", "nomad", "vue", "svelte",
    "css", "scss", "sass", "less", "wasm", "awk", "sed", "reg", "inf", "lnk",
    # NOTE: .html/.htm are deliberately allowed — Meeting Notes (MoM) are delivered as .html documents.
})

_EXT_RE = re.compile(r"\.([A-Za-z0-9]+)$")


def is_blocked_code_filename(filename: Any) -> bool:
    """True for a file name whose type is source code, a script or an executable."""
    if not is_enabled() or not isinstance(filename, str):
        return False
    name = filename.strip().strip('"').strip("'").lower()
    base = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if base in ("makefile", "dockerfile", "jenkinsfile", "vagrantfile", "procfile", "gemfile", "rakefile"):
        return True
    m = _EXT_RE.search(base)
    return bool(m and m.group(1) in BLOCKED_CODE_EXTENSIONS)

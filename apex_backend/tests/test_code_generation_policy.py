"""Tests for code_generation_policy: what is blocked, what must NOT be, and the output filters."""

import pytest

import app.core.code_generation_policy as cgp
from app.core.code_generation_policy import (
    CODE_OMITTED_NOTICE,
    CodeBlockingQueue,
    CodeFenceStreamFilter,
    is_blocked_code_filename,
    is_code_generation_request,
    strip_code_blocks,
)

# ── requests that must be refused ───────────────────────────────────────────────
BLOCK = [
    "write a python script to read a csv file",
    "Write me a Python program that sorts a list",
    "Can you create a function to calculate compound interest?",
    "generate code for a login page",
    "give me the code",
    "show me code to connect to oracle",
    "how do I reverse a string in python",
    "how to read excel using pandas",
    "convert this to java",
    "translate this function into c#",
    "build a REST API for user management",
    "create a web app for tracking expenses",
    "write a sql query to get top 10 traded stocks",
    "Need a SQL query to join orders and customers",
    "write a regex for email validation",
    "write a bash script to back up a folder",
    "give me a powershell command to list running services",
    "create a VBA macro to merge sheets",
    "make a selenium bot to log in",
    "write unit tests for this class",
    "implement quicksort",
    "implement binary search algorithm in java",
    "code it in javascript",
    "write a dockerfile for a flask app",
    "create a terraform module for an s3 bucket",
    "fix this code",
    "debug my python script",
    "refactor the following function",
    "def add(a, b):\n    return a - b\n\nfix this, it returns the wrong value",
    "```js\nconst x = 1\n```\nwhy is this not working, fix it",
    "SELECT * FROM trades WHERE qty > 10\nthis query has an error, correct it",
    "write pseudo code for login",
    "python program to check prime number",
    "Java code for bubble sort",
    "build a chatbot in react",
    "automate this with a script",
    "create a scraper to fetch nse prices",
    "write a program to calculate EMI",
    "create a script that renames files in a folder",
    "build a website for our team",
    "develop a dashboard in streamlit using python",
    "write a query to fetch all trades from the orders table",
    "give me a shell script for log rotation",
    "write a selenium test script",
    "build a react frontend for the portal",
    "create a react component for a login form",
    "write a shell command to find large files",
    "node script to call an api",
    "write excel vba code to highlight duplicates",
    "convert this logic to typescript",
]

# ── everyday requests that must NOT be refused ─────────────────────────────────
ALLOW = [
    "hello",
    "What is the scrip code for Reliance?",
    "give me the ISIN code of TCS",
    "what does error code 500 mean on the portal",
    "Summarise our code of conduct policy",
    "What is the IFSC code of the Fort branch?",
    "write an email to my manager about leave",
    "create a presentation on index funds",
    "generate a report on Q3 turnover",
    "draft a letter to the exchange about the delay",
    "make a summary of this pdf",
    "Create a 5-slide deck on market surveillance",
    "write minutes of meeting from these notes",
    "what is python",
    "explain object oriented programming in simple words",
    "what is the difference between SQL and NoSQL databases",
    "what is an API",
    "explain what machine learning is",
    "Translate this paragraph into Hindi",
    "convert this paragraph to bullet points",
    "fix the grammar in this paragraph",
    "update the table with Q4 numbers",
    "build a strategy for client onboarding",
    "create a project plan for the migration",
    "what is the status code of my ticket",
    "what are the product codes in the circular",
    "share the dress code for the event",
    "generate a QR code poster text",
    "List the risk factors in the DRHP",
    "compare these two excel files",
    "What is NSE's market share in equity derivatives?",
    # business senses of software-ish words
    "write a leave application to my manager",
    "create an application form for KYC",
    "help me fill the IPO application",
    "develop a training program for new joiners",
    "create a loyalty programme for members",
    "write a procedure for client onboarding",
    "create a standard operating procedure for settlement",
    "create an implementation plan for the new margin rules",
    "implement the new margin policy",
    "design a compensation package for interns",
    "suggest a method for evaluating vendors",
    "create a training module on cyber security",
    "draft a query letter to the registrar",
    "respond to these client queries politely",
    "write a script for the product launch video",
    "write a speech script for the townhall",
    "prepare a call script for the helpdesk team",
    "write content for our website homepage",
    "create an automation roadmap for operations",
    "build the components of our go-to-market strategy",
    "what is the source of this data",
    "request an extension for the filing deadline",
    "make a function plan for the annual day",
    # English / finance words that are also technology names
    "how should our team react to the market crash",
    "how to react to a margin call",
    "express gratitude to the team in a short note",
    "list of shell companies flagged by SEBI",
    "process the trades in batch at end of day",
    "prepare the general assembly agenda",
    "in spring 2026 we launched a new index",
    "convert this payment instruction to SWIFT format",
    "write the newsletter email in HTML",
    "what python version should I install on my laptop",
    "connect me to the oracle support team",
    "send the files with node details to the network team",
    "the r squared of the regression is low, what does it mean",
    # broad verbs + words that are not necessarily code
    "give me the NSE app download link",
    "share the API documentation link with the vendor",
    "update the app on my phone",
    "explain the functions of the clearing corporation",
    "show me the algorithm NSE uses for price bands, in plain words",
    "give me the code for TCS",
    "what is the code for Reliance Industries",
    "need the bot access approval process",
    "that. im developer in python sql",
    "I'm a developer in Python and SQL",
    "I am a senior software engineer in python sql",
    "my background is in Python and SQL",
    "who am i — I'm a Python SQL developer",
]


@pytest.mark.parametrize("text", BLOCK)
def test_code_requests_are_blocked(text):
    assert is_code_generation_request(text), text


@pytest.mark.parametrize("text", ALLOW)
def test_normal_requests_are_allowed(text):
    assert not is_code_generation_request(text), text


def test_code_debugger_hint_is_blocked_even_with_harmless_text():
    assert is_code_generation_request("please look at the attached file", hint="code debugger")


# ── final-answer filter ─────────────────────────────────────────────────────────
def test_strip_code_blocks_removes_fenced_code_and_keeps_prose():
    text = "Here is how:\n\n```python\nprint('hi')\n```\n\nThat prints hi."
    out, removed = strip_code_blocks(text)
    assert removed
    assert "print(" not in out
    assert "Here is how:" in out and "That prints hi." in out
    assert "Code omitted" in out


def test_strip_code_blocks_handles_tilde_and_unterminated_fences():
    out, removed = strip_code_blocks("A\n~~~\nrm -rf /\n~~~\nB\n```sh\necho unterminated")
    assert removed
    assert "rm -rf" not in out and "echo" not in out
    assert out.startswith("A") and "B" in out


def test_strip_code_blocks_leaves_plain_text_untouched():
    text = "No code here, just `inline` words."
    assert strip_code_blocks(text) == (text, False)


# ── streaming filter ────────────────────────────────────────────────────────────
def _stream(chunks):
    f = CodeFenceStreamFilter()
    return "".join(f.feed(c) for c in chunks) + f.flush()


def test_stream_filter_hides_code_split_across_tokens():
    chunks = ["Steps:\n", "`", "``py", "thon\nimport os\n", "os.remove('x')\n`", "``\n", "Done."]
    out = _stream(chunks)
    assert "import os" not in out and "os.remove" not in out
    assert out.startswith("Steps:") and out.endswith("Done.")
    assert out.count("Code omitted") == 1


def test_stream_filter_passes_normal_text_and_inline_backticks():
    assert _stream(["Use the ", "`ls`", " command? No - ", "just text."]) == "Use the `ls` command? No - just text."


def test_stream_filter_withholds_unterminated_block():
    out = _stream(["intro\n```\n", "secret code\n", "more code"])
    assert "secret" not in out and "more code" not in out


# ── queue wrapper (what the chat route uses) ────────────────────────────────────
class _ListQueue:
    def __init__(self):
        self.items = []

    def put(self, item):
        self.items.append(item)


def test_queue_filters_tokens_answer_and_script_artifacts():
    inner = _ListQueue()
    q = CodeBlockingQueue(inner)
    for t in ["Sure:\n```", "py\nprint(1)\n", "```\nbye"]:
        q.put(("token", {"content": t}))
    q.put(("answer", {"content": "Sure:\n```py\nprint(1)\n```\nbye"}))
    q.put(("artifact", {"type": "file", "filename": "run.py", "download_id": "x"}))
    q.put(("artifact", {"type": "pdf", "filename": "report.pdf", "download_id": "y"}))
    q.put(None)

    tokens = "".join(d["content"] for e, d in [i for i in inner.items if i] if e == "token")
    answer = [d["content"] for e, d in [i for i in inner.items if i] if e == "answer"][0]
    artifacts = [d["filename"] for e, d in [i for i in inner.items if i] if e == "artifact"]
    assert "print(1)" not in tokens and "print(1)" not in answer
    assert "bye" in tokens and "bye" in answer
    assert artifacts == ["report.pdf"]
    assert inner.items[-1] is None
    assert q.removed_code


# ── file types ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("name", ["run.py", "deploy.SH", "x.bat", "a.ps1", "app.js", "Main.java", "q.sql", "Dockerfile", "build/Makefile", "tool.exe"])
def test_script_filenames_are_blocked(name):
    assert is_blocked_code_filename(name)


@pytest.mark.parametrize("name", ["report.pdf", "data.xlsx", "deck.pptx", "notes.docx", "MOM_x.html", "summary.txt", "readme.md", "out.csv", None, ""])
def test_document_filenames_are_allowed(name):
    assert not is_blocked_code_filename(name)


def test_switch_off_disables_file_block(monkeypatch):
    monkeypatch.setenv("APEX_BLOCK_CODE_GENERATION", "0")
    assert not cgp.is_enabled()
    assert not is_blocked_code_filename("run.py")

"""Map UI bubble hints (from apex-ashish ChatInput) to LLM instructions.

Keep in sync with apex-ashish/lib/intent-prompts.ts
"""

from typing import Optional


def intent_instruction_from_hint(hint: Optional[str]) -> Optional[str]:
    """Return extra system-style instructions for the LLM, or None if no bubble intent."""
    if not hint:
        return None
    h = hint.strip()
    if not h:
        return None

    # Email Assistant — CONTROL_KEY-dialog_002|tone-Formal|...
    if h.startswith("CONTROL_KEY-dialog_002|") or (
        "CONTROL_KEY" in h and "tone-Formal" in h
    ):
        return (
            "The user selected **Email Assistant**.\n"
            "Write a complete, professional email draft for their topic or situation.\n"
            "Include: Subject line, greeting, clear body paragraphs, and sign-off.\n"
            "Tone: formal, concise, and clear. Plain text unless they explicitly want HTML.\n"
            "If they attached an email file (.eml/.msg), base the reply on that thread.\n"
        )

    if h.lower() == "image summary":
        # NOTE: Keep this soft. If we demand a rigid section template here it
        # leaks into every follow-up turn (because session images get re-bound)
        # and the assistant starts producing OCR dumps for "explain to a kid"
        # style questions. The vision LLM already knows how to summarize.
        return (
            "The user selected **Image Summary**.\n"
            "Give a clear, natural-language summary of the attached image(s): "
            "what is shown, the most important visible text, and the main "
            "takeaways. Keep it readable -- short paragraphs or bullets are "
            "fine, but do NOT force rigid headers like 'Overview / OCR / "
            "Entities / Observations / Ambiguities'.\n"
        )

    if h.lower() == "pdf summary":
        return (
            "The user selected **PDF Summary**.\n"
            "Provide a structured summary: document purpose, main sections, key facts, risks or numbers, "
            "and conclusions. Use markdown headings and bullets. Ground statements in the file content.\n"
        )

    if h.lower() == "code debugger":
        from apex_backend.core import code_generation_policy as code_policy

        if code_policy.is_enabled():
            # Requests with this hint are refused by routes_chat before reaching the LLM; this is
            # the fallback wording if the hint ever arrives some other way.
            return (
                "The user selected **Code Debugger**, but code generation is not permitted in this "
                "environment. Explain issues and root causes in plain language only; do not write, "
                "fix or rewrite any code.\n"
            )
        return (
            "The user selected **Code Debugger**.\n"
            "Act as a senior developer: diagnose issues, explain root causes, propose fixes with code snippets "
            "in markdown fences, and mention tests or edge cases.\n"
        )

    # Meeting notes — CONTROL_KEY-mom|request_type-bubble
    if h.startswith("CONTROL_KEY-mom|") or "request_type-bubble" in h:
        return (
            "The user selected **Meeting Notes**.\n"
            "Produce structured meeting minutes: title/date, attendees (if known), agenda, discussion summary, "
            "decisions, action items with owners, and next steps. If a transcript is attached, extract from it.\n"
        )

    return None

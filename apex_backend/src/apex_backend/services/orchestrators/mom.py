"""
Agentic MOM (Minutes of Meeting) Generator
==========================================
Architecture: Multi-pass agentic pipeline via APEX llm_client
"""

import json
import re
import time
from typing import Optional, List, Dict, Any
from datetime import datetime

from apex_backend.libs.llm import chat
from apex_backend.core.guardrail_blocks import raise_if_blocked

# Chunk size: ~4500 words (~6k tokens) — safe for 8k context models
CHUNK_WORD_LIMIT = 4500
CHUNK_OVERLAP    = 200

def word_count(text: str) -> int:
    return len(text.split())

# ─── Transcript Intelligence ──────────────────────────────────────────────────

def detect_transcript_format(text: str) -> dict:
    """Detect metadata from transcript: meeting title, date, duration, participants."""
    meta = {
        "title":        "Meeting",
        "date":         "",
        "duration":     "",
        "participants": [],
    }

    # --- Title
    title_match = re.search(r"^(.+?)\n", text.strip())
    if title_match:
        meta["title"] = title_match.group(1).strip().strip("*")

    # --- Date patterns
    date_patterns = [
        r"\b(\d{1,2}\s+\w+\s+\d{4})\b",
        r"\b(\d{4}-\d{2}-\d{2})\b",
        r"\b(\d{1,2}/\d{1,2}/\d{4})\b",
        r"\b(\w+ \d{1,2},\s*\d{4})\b",
        r"(\d{8}_\d{6})",
    ]
    for pat in date_patterns:
        m = re.search(pat, text[:500])
        if m:
            meta["date"] = m.group(1)
            break

    # Duration patterns
    dur_patterns = [
        r"(\d+m\s*\d+s)",
        r"(\d+:\d+:\d+)",
        r"Duration[:\s]+(\d[\d\s:msh]+)",
    ]
    for pat in dur_patterns:
        m = re.search(pat, text[:500], re.IGNORECASE)
        if m:
            meta["duration"] = m.group(1)
            break

    # Participants
    seen_speakers = set()
    speaker_line_re = re.compile(r"^(.+?)\s+(\d{1,2}:\d{2})\s*$", re.MULTILINE)

    for m in speaker_line_re.finditer(text):
        raw  = m.group(1).strip()
        if any(skip in raw.lower() for skip in ["recording", "transcription", "started", "meeting"]):
            continue
        display = re.sub(r"\s*\(.*?\)", "", raw).strip()
        if display and len(display) < 80 and display not in seen_speakers:
            seen_speakers.add(display)
            meta["participants"].append(display)

    if not meta["participants"]:
        sp3 = re.findall(r"^([A-Z][a-zA-Z ]{1,40}):\s+\S", text, re.MULTILINE)
        meta["participants"] = list(dict.fromkeys(sp3))[:20]

    return meta


def smart_chunk_transcript(text: str, word_limit: int = CHUNK_WORD_LIMIT,
                           overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split long transcripts into overlapping chunks. Respects speaker boundaries."""
    words = text.split()
    total = len(words)

    if total <= word_limit:
        return [text]

    chunks = []
    start  = 0

    while start < total:
        end = min(start + word_limit, total)
        if end < total:
            chunk_words = words[start:end]
            chunk_text  = " ".join(chunk_words)

            speaker_boundaries = list(re.finditer(
                r"\n[A-Z][^\n]{2,50}\s+\d+:\d+", chunk_text
            ))
            if speaker_boundaries:
                last_boundary = speaker_boundaries[-1]
                cut_pos       = last_boundary.start()
                cut_text = chunk_text[:cut_pos]
                chunks.append(cut_text.strip())
                rewind_words = len(cut_text.split())
                start        = start + rewind_words - overlap
            else:
                chunks.append(chunk_text.strip())
                start = end - overlap
        else:
            chunks.append(" ".join(words[start:end]).strip())
            break

    return [c for c in chunks if c.strip()]


# ─── Agentic Pipeline ─────────────────────────────────────────────────────────

EXTRACTION_SYSTEM = """You are an expert meeting analyst. Given a segment of a meeting transcript,
extract structured information in valid JSON only (no markdown, no preamble).

Return this exact structure:
{
  "topics_discussed": [
    {
      "topic": "string",
      "summary": "2-4 sentence description of what was discussed",
      "sub_points": ["bullet string", ...],
      "sentiment": "positive|neutral|concern|urgent"
    }
  ],
  "decisions_made": [
    {
      "decision": "Clear statement of what was decided",
      "rationale": "Why this was decided (if mentioned)",
      "owner": "Person responsible (if mentioned)"
    }
  ],
  "action_items": [
    {
      "task": "Specific task to be done",
      "owner": "Person responsible",
      "deadline": "Deadline if mentioned, else null",
      "priority": "high|medium|low"
    }
  ],
  "blockers": [
    {
      "issue": "Description of blocker",
      "impact": "What it blocks",
      "owner": "Who needs to resolve"
    }
  ],
  "open_questions": ["string", ...],
  "participants_in_segment": ["name", ...]
}

Be thorough but precise. Infer owner from context if not explicitly stated. Mark priority based on
urgency language ("blocker", "critical", "priority", "before release" = high, else medium/low).
"""

SYNTHESIS_SYSTEM = """You are a senior technical program manager generating a professional
Minutes of Meeting (MOM) document. You have been given structured extractions from multiple
segments of a meeting transcript. Synthesize them into a single, polished, comprehensive MOM.

RULES:
- Merge duplicate topics intelligently — don't repeat the same topic twice
- Consolidate all action items, removing duplicates
- Resolve any contradictions by noting both perspectives
- Prioritise clarity, brevity, and actionability
- Use professional language — no filler phrases
- Group related action items by owner for readability
- Highlight blockers and urgent items prominently

Output format: MARKDOWN ONLY — no JSON, no preamble."""


SYNTHESIS_MOM_TEMPLATE = """
# Minutes of Meeting

**Meeting:** {title}
**Date:** {date}
**Duration:** {duration}
**Attendees:** {attendees}
**Recorded By:** AI-Powered MOM Generator
**Generated On:** {generated_on}

---

## 1. Executive Summary

[2-4 sentences covering the purpose and key outcomes of the meeting]

---

## 2. Agenda / Topics Discussed

[For each major topic discussed:]
### [Topic Name]
- **Discussion:** [What was discussed]
- **Outcome:** [What was decided or concluded]
- **Status:** [Resolved / Pending / Blocked]

---

## 3. Key Decisions Made

| # | Decision | Owner | Rationale |
|---|----------|-------|-----------|
| 1 | ...      | ...   | ...       |

---

## 4. Action Items

| # | Task | Owner | Priority | Deadline |
|---|------|-------|----------|----------|
| 1 | ...  | ...   | High     | ...      |

---

## 5. Blockers & Open Issues

| # | Issue | Impact | Owner |
|---|-------|--------|-------|
| 1 | ...   | ...    | ...   |

---

## 6. Open Questions

- [Question 1]

---

## 7. Next Steps

[Summary of what each team needs to do before the next meeting]

---

*MOM generated using APEX Agentic Minutes Generator*
"""


def extract_chunk(chunk: str, chunk_idx: int, total_chunks: int) -> dict:
    user_prompt = f"""Segment {chunk_idx}/{total_chunks} of meeting transcript:

---
{chunk}
---

Extract all topics, decisions, action items, blockers, and open questions from this segment.
Return only valid JSON."""

    raw = chat(
        [
            {"role": "system", "content": EXTRACTION_SYSTEM},
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.2,
        max_tokens=3000,
        call_site="mom_extract",
    )
    raise_if_blocked(raw)

    raw = str(raw).strip()
    raw = re.sub(r"^```json\s*", "", raw)
    raw = re.sub(r"^```\s*", "", raw)
    raw = re.sub(r"\n?```\s*$", "", raw)

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except Exception:
                pass
        return {
            "topics_discussed": [],
            "decisions_made": [],
            "action_items": [],
            "blockers": [],
            "open_questions": [],
            "participants_in_segment": [],
        }


def synthesize_extractions(extractions: list[dict], meta: dict) -> str:
    all_topics    = []
    all_decisions = []
    all_actions   = []
    all_blockers  = []
    all_questions = []
    all_participants = set(meta["participants"])

    for ext in extractions:
        all_topics    += ext.get("topics_discussed", [])
        all_decisions += ext.get("decisions_made", [])
        all_actions   += ext.get("action_items", [])
        all_blockers  += ext.get("blockers", [])
        all_questions += ext.get("open_questions", [])
        for p in ext.get("participants_in_segment", []):
            all_participants.add(p)

    combined_json = json.dumps({
        "meeting_metadata": meta,
        "topics_discussed":  all_topics,
        "decisions_made":    all_decisions,
        "action_items":      all_actions,
        "blockers":          all_blockers,
        "open_questions":    all_questions,
        "all_participants":  list(all_participants),
    }, indent=2)

    template_hint = SYNTHESIS_MOM_TEMPLATE.format(
        title        = meta["title"],
        date         = meta["date"] or "N/A",
        duration     = meta["duration"] or "N/A",
        attendees    = ", ".join(meta["participants"]) or "See participants",
        generated_on = datetime.now().strftime("%d %B %Y, %I:%M %p"),
    )

    user_prompt = f"""
You have been given structured extractions from {len(extractions)} segment(s) of a meeting.
Use the MOM template structure below as your guide and produce a clean, professional MOM in Markdown.

STRUCTURED EXTRACTIONS:
{combined_json}

MOM TEMPLATE STRUCTURE (follow this layout):
{template_hint}

Now produce the final MOM. Be precise, actionable, and professional.
Replace [placeholders] with real content from the extractions.
Don't skip any sections even if data is sparse — use "None identified" if needed.
"""

    res = chat(
        [
            {"role": "system", "content": SYNTHESIS_SYSTEM},
            {"role": "user", "content": user_prompt}
        ],
        temperature=0.3,
        max_tokens=6000,
        call_site="mom_synthesis",
    )
    raise_if_blocked(res)
    return str(res)


class MomCallbacks:
    def __init__(self, on_phase=None):
        self._on_phase = on_phase

    def phase(self, code: str, msg: str):
        if self._on_phase:
            try:
                self._on_phase(code, msg)
            except Exception:
                pass


def run_mom_generation(user_query: str, store, callbacks: Optional[MomCallbacks] = None) -> Dict[str, Any]:
    cb = callbacks or MomCallbacks()
    
    cb.phase("GATHER", "Scanning uploaded transcript files...")
    
    # Grab the text of the first docx found
    # Docx text extraction already happens in FileStore when uploaded.
    raw_text = ""
    source_name = "transcript.docx"
    
    # According to requirements, this pipeline strictly uses the first .docx
    for k, wf in getattr(store, "word_files", {}).items():
        if k.lower().endswith(".docx"):
            raw_text = getattr(wf, "text", "")
            source_name = k
            break
            
    if not raw_text.strip():
        # Fallback if the user uploaded something but store hasn't populated it or it was empty
        return {
            "report": "No extractable text found in the attached `.docx` file. Please ensure it is a valid meeting transcript.",
            "mom_bytes": b"",
            "mom_filename": "",
            "confidence": 1.0,
            "unverified": [],
            "followup_questions": []
        }
        
    wc = word_count(raw_text)
    
    cb.phase("GATHER", f"Detecting meeting metadata from '{source_name}' ({wc:,} words)...")
    meta = detect_transcript_format(raw_text)
    
    cb.phase("OUTLINE", "Analyzing and chunking transcript length...")
    chunks = smart_chunk_transcript(raw_text)
    n_chunks = len(chunks)
    
    extractions = []
    for i, chunk in enumerate(chunks, 1):
        cb.phase("OUTLINE", f"Extraction agent: Processing segment {i}/{n_chunks} ({word_count(chunk):,} words)...")
        ext = extract_chunk(chunk, i, n_chunks)
        extractions.append(ext)
        
    cb.phase("BUILD", "Synthesis agent: generating polished Minutes of Meeting...")
    final_mom = synthesize_extractions(extractions, meta)
    
    cb.phase("BUILD", "Drafting an email summary template for quick sharing...")
    email_draft_prompt = f"""You are an executive assistant. Based strictly on the following Meeting Minutes, write a short, professional email summarizing the meeting that can be immediately copy-pasted to attendees.
Include:
1. A concise email greeting (e.g. "Hi Team,") and a 2-3 sentence overview of the meeting outcome.
2. A small markdown table containing the key Action Items (Task, Assigned To). If none exist, omit the table.
3. A small markdown table of Key Decisions made. If none exist, omit the table.
4. A brief closing line.

MOM:
{final_mom}

Return ONLY the email draft. Do NOT enclose the entire response in markdown code blocks like ```markdown."""
    
    try:
        email_draft_res = chat(
            [
                {"role": "system", "content": "You are a highly efficient executive assistant."},
                {"role": "user", "content": email_draft_prompt}
            ],
            temperature=0.3,
            max_tokens=1500,
            call_site="mom_email",
        )
        raise_if_blocked(email_draft_res)
        email_draft_txt = str(email_draft_res).strip()
        email_draft_txt = re.sub(r"^```(markdown|md)?\s*", "", email_draft_txt)
        email_draft_txt = re.sub(r"\n?```\s*$", "", email_draft_txt)
    except Exception as e:
        email_draft_txt = f"> *(Failed to generate email draft: {e})*"
    
    report_lines = [
        f"✅ **Minutes of Meeting Generated!**",
        "",
        f"**Source:** `{source_name}`",
        f"**Words Analyzed:** {wc:,}",
        f"**Topics Discovered:** {sum(len(e.get('topics_discussed', [])) for e in extractions)}",
        f"**Action Items:** {sum(len(e.get('action_items', [])) for e in extractions)}",
        "",
        "I have generated a detailed meeting report (available below). "
        "To quickly share the updates with your team, here is a drafted email you can copy and paste:",
        "",
        "---",
        email_draft_txt,
        "---"
    ]
    # Convert to beautiful HTML for PMOs and senior leadership
    try:
        import markdown
        html_body = markdown.markdown(final_mom, extensions=['tables'])
    except ImportError:
        html_body = f"<pre style='font-family: inherit; white-space: pre-wrap; font-size: 1rem;'>{final_mom}</pre>"

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Meeting Minutes: {meta['title']}</title>
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;600;700&display=swap');
    body {{
        margin: 0; padding: 40px 20px;
        background: linear-gradient(135deg, #f8fafc 0%, #f1f5f9 100%);
        font-family: 'Inter', sans-serif;
        color: #334155; line-height: 1.6;
    }}
    .container {{
        max-width: 900px; margin: 0 auto;
        background: #ffffff;
        padding: 50px;
        border-radius: 12px;
        box-shadow: 0 4px 20px rgba(0, 0, 0, 0.04);
    }}
    h1 {{ color: #0f172a; font-size: 2.2rem; margin-top: 0; text-align: center; border-bottom: 3px solid #3b82f6; padding-bottom: 20px; }}
    h2 {{ color: #1d4ed8; font-size: 1.5rem; margin-top: 2rem; border-bottom: 1px solid #e2e8f0; padding-bottom: 8px;}}
    h3 {{ color: #334155; font-size: 1.25rem; margin-top: 1.5rem; }}
    p {{ margin-bottom: 1rem; }}
    ul, ol {{ margin-bottom: 1rem; padding-left: 20px; }}
    li {{ margin-bottom: 0.5rem; }}
    table {{ width: 100%; border-collapse: collapse; margin: 20px 0; font-size: 0.95rem; border: 1px solid #e2e8f0; border-radius: 6px; overflow: hidden; }}
    th, td {{ padding: 12px 16px; text-align: left; border-bottom: 1px solid #e2e8f0; }}
    thead tr {{ background-color: #f8fafc; color: #475569; font-weight: 600; text-transform: uppercase; font-size: 0.85rem; letter-spacing: 0.05em; }}
    tbody tr:hover {{ background-color: #f1f5f9; transition: background-color 0.2s ease; }}
    strong {{ color: #0f172a; }}
    em {{ color: #64748b; font-style: italic; }}
    blockquote {{ margin: 20px 0; padding: 15px 25px; background: #eff6ff; border-left: 4px solid #3b82f6; border-radius: 4px; font-style: italic; color: #1e3a8a; }}
    .footer {{ text-align: center; margin-top: 50px; font-size: 0.85rem; color: #94a3b8; border-top: 1px solid #f1f5f9; padding-top: 20px; }}
</style>
</head>
<body>
<div class="container">
    {html_body}
    <div class="footer">Generated intuitively by APEX Agentic Intelligence</div>
</div>
</body>
</html>"""

    safe_name = re.sub(r"[^\w\-]", "_", meta["title"])
    fname = f"MOM_{safe_name}_{datetime.now().strftime('%Y%m%d_%H%M')}.html"

    return {
        "report": "\n".join(report_lines),
        "mom_bytes": html_content.encode("utf-8"),
        "mom_filename": fname,
        "confidence": 1.0,
        "unverified": [],
        "followup_questions": [
            "What were the biggest blockers discussed?",
            "Summarize the action items for me.",
            "Was there any tension or disagreement over a topic?"
        ]
    }

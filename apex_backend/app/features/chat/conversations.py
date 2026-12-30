"""Conversation CRUD endpoints — backed by Redis.

The frontend URL-encodes literal {Conversation} as a path segment.
FastAPI sees it as a path parameter — we accept but ignore the value.
"""

import logging
import os
import re
from typing import Any, Dict, List

import redis
from fastapi import APIRouter, BackgroundTasks, Query, Request
from fastapi.responses import JSONResponse
from app.core.logging.structured_logging import get_logger, request_id_var
from app.shared import redis_store
from app.shared.session_manager import session_manager
from app.models import (
    Conversation,
    PatchConversationBody,
    SaveConversationBody,
)

router = APIRouter()
logger = get_logger("apex.routes_conversations")

_MAX_ID_LEN = 256
_VALID_ID_RE = re.compile(r'^[\w\-]{1,256}$')


def _validate_id(value: str | None, field_name: str) -> str | None:
    """Return error message if id is invalid, else None."""
    if not value or not isinstance(value, str) or not value.strip():
        return f"{field_name} is required."
    if len(value) > _MAX_ID_LEN:
        return f"{field_name} exceeds maximum length."
    return None


def _clean_preview_text(text: str, max_len: int = 120) -> str:
    if not text:
        return ""
    out = str(text).replace("\n", " ").strip()
    out = " ".join(out.split())
    if len(out) > max_len:
        return out[: max_len - 1].rstrip() + "…"
    return out


# ── Save ─────────────────────────────────────────────────────────────────────

@router.post("/save-conversation/{_param}")
@router.post("/save-conversation")
async def save_conversation(request: Request, _param: str = ""):
    req_id = request_id_var.get(None) or "-"
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={
            "success": False, "error_code": "INVALID_JSON",
            "message": "Request body must be valid JSON.", "request_id": req_id,
        })

    try:
        payload = SaveConversationBody(**body)
    except Exception as exc:
        logger.warning("save_conversation parse error: %s", exc)
        return JSONResponse(status_code=422, content={
            "success": False, "error_code": "VALIDATION_ERROR",
            "message": "Invalid conversation data.", "request_id": req_id,
        })

    conv = Conversation(
        converse_id=payload.converse_id,
        name=payload.name,
        login_id=payload.login_id,
        session_id=payload.session_id,
        last_modified_time=payload.last_modified_time,
        tool_id=payload.tool_id,
        bump_activity=payload.bump_activity,
    )

    messages = None
    if conv.login_id and conv.session_id:
        history = session_manager.get_history(conv.login_id, conv.session_id)
        if history:
            messages = [
                {"text": m["content"], "role": m["role"]}
                for m in history
            ]

    try:
        result = redis_store.save_conversation(
            converse_id=conv.converse_id,
            name=conv.name,
            login_id=conv.login_id or "default_user",
            session_id=conv.session_id or "",
            last_modified_time=conv.last_modified_time,
            tool_id=conv.tool_id,
            messages=messages,
            bump_activity=conv.bump_activity,
            starred=payload.starred,
        )
    except redis.RedisError as exc:
        logger.error("save_conversation Redis error: %s", exc, extra={"redis_config": {
            "host": os.environ.get("REDIS_HOST", "127.0.0.1"),
            "port": int(os.environ.get("REDIS_PORT", "6379")),
            "db": int(os.environ.get("REDIS_DB", "0")),
        }})
        return JSONResponse(status_code=503, content={
            "success": False, "error_code": "REDIS_UNAVAILABLE",
            "message": f"Conversation could not be saved. Redis error: {str(exc)}",
            "request_id": req_id,
        })
    except Exception as exc:
        logger.error("save_conversation unexpected error: %s", exc, exc_info=True)
        return JSONResponse(status_code=500, content={
            "success": False, "error_code": "INTERNAL_ERROR",
            "message": "An unexpected error occurred while saving the conversation.",
            "request_id": req_id,
        })
    return result


# ── List ─────────────────────────────────────────────────────────────────────

@router.post("/list-conversations/{_param}")
@router.post("/list-conversations")
async def list_conversations(request: Request, _param: str = ""):
    req_id = request_id_var.get(None) or "-"
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={
            "success": False, "error_code": "INVALID_JSON",
            "message": "Request body must be valid JSON.", "request_id": req_id,
        })
    login_id = body.get("login_id", "default_user")
    try:
        items = redis_store.list_conversations(login_id)
        return {"conversations": items}
    except redis.RedisError as exc:
        logger.error("list_conversations Redis error: %s", exc)
        return []


# ── Load ─────────────────────────────────────────────────────────────────────

@router.post("/load-conversation/{_param}")
@router.post("/load-conversation")
async def load_conversation(request: Request, _param: str = ""):
    req_id = request_id_var.get(None) or "-"
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={
            "success": False, "error_code": "INVALID_JSON",
            "message": "Request body must be valid JSON.", "request_id": req_id,
        })
    converse_id = body.get("converse_id")
    if not converse_id:
        return []

    try:
        messages = redis_store.load_conversation(converse_id)
    except redis.RedisError as exc:
        logger.error("load_conversation Redis error for %s: %s", converse_id, exc)
        return []

    login_id = body.get("login_id", "default_user")
    session_id = body.get("session_id", "")
    if login_id and session_id:
        restored = [
            {"role": m.get("role", "user"), "content": m.get("text", "")}
            for m in messages
        ]
        session_manager.set_history(login_id, session_id, restored)

    return messages


# ── Delete ───────────────────────────────────────────────────────────────────

def _memory_owner(request: Request, body_login_id: str, stored_owner: str) -> str:
    """Whose memory of the conversation may be deleted; "" when that is not certain.

    With auth on only the signed-in user's own; otherwise the login the
    conversation was saved for (or, in trusted local development, the body's).
    """
    from app.core.auth.jwt_auth import is_auth_enabled
    from app.features.chat.admission import (
        _bearer_payload_from_http_request,
        _dev_trust_body_user_for_profile,
    )

    if is_auth_enabled():
        sub = str((_bearer_payload_from_http_request(request) or {}).get("sub") or "").strip()
        return sub if not stored_owner or stored_owner == sub else ""
    if stored_owner:
        return stored_owner
    return body_login_id if _dev_trust_body_user_for_profile() else ""


def _forget_conversation_memory(login_id: str, conversation_id: str) -> None:
    """Remove the memory copy too, so a deleted chat cannot resurface in answers."""
    from app.features.memory.runtime import get_memory_manager

    mm = get_memory_manager()
    if mm is None:
        return
    try:
        mm.run_coroutine_threadsafe(mm.forget_conversation(login_id, conversation_id), timeout=60)
    except Exception as exc:
        logger.warning("delete_conversation memory cleanup failed: %s", type(exc).__name__)


@router.post("/delete-conversation/{_param}")
@router.post("/delete-conversation")
async def delete_conversation(request: Request, background: BackgroundTasks, _param: str = ""):
    req_id = request_id_var.get(None) or "-"
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={
            "success": False, "error_code": "INVALID_JSON",
            "message": "Request body must be valid JSON.", "request_id": req_id,
        })
    converse_id = body.get("converse_id")
    if not converse_id or not isinstance(converse_id, str) or not converse_id.strip():
        return JSONResponse(status_code=422, content={
            "success": False,
            "error_code": "VALIDATION_ERROR",
            "message": "converse_id is required.",
            "request_id": req_id,
        })
    converse_id = converse_id.strip()
    stored_owner = ""
    try:
        stored_owner = str(redis_store.get_redis().hget(f"conv:{converse_id}", "login_id") or "").strip()
        redis_store.delete_conversation(converse_id)
    except redis.RedisError as exc:
        logger.error("delete_conversation Redis error: %s", exc)
    owner = _memory_owner(request, str(body.get("login_id") or "").strip(), stored_owner)
    if owner:
        background.add_task(_forget_conversation_memory, owner, converse_id)
    return {"success": True}


# ── Clear History ────────────────────────────────────────────────────────────

@router.post("/clear-conversation-history/{_param}")
@router.post("/clear-conversation-history")
async def clear_conversation_history(request: Request, _param: str = ""):
    req_id = request_id_var.get(None) or "-"
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={
            "success": False, "error_code": "INVALID_JSON",
            "message": "Request body must be valid JSON.", "request_id": req_id,
        })
    converse_id = body.get("converse_id")
    login_id = body.get("login_id", "default_user")
    session_id = body.get("session_id", "")

    if converse_id:
        try:
            redis_store.clear_conversation_history(converse_id)
        except redis.RedisError as exc:
            logger.error("clear_conversation_history Redis error: %s", exc)

    if login_id and session_id:
        session_manager.clear_history(login_id, session_id)

    return {"success": True}


# ── GET endpoints (apex-ashish frontend format) ─────────────────────────────

@router.get("/conversations")
async def list_conversations_get(
    user: str = Query("default_user"),
    tool_id: str = Query("chatbot"),
):
    """GET /conversations?user=X&tool_id=Y — used by apex-ashish frontend."""
    try:
        convs = redis_store.list_conversations(user, tool_id)
    except redis.exceptions.RedisError as e:
        # Without Redis the sidebar would 500; return empty so the UI still loads.
        logging.getLogger(__name__).warning("list_conversations Redis error: %s", e)
        convs = []
    # Add extra fields the frontend expects
    for conv in convs:
        cid = conv.get("converse_id", "")
        title = conv.get("name", "") or ""
        preview = ""
        if cid:
            try:
                preview = redis_store.load_conversation_preview(cid)
            except redis.exceptions.RedisError as e:
                logging.getLogger(__name__).warning(
                    "load_conversation_preview Redis error for %s: %s", cid, e
                )
        conv["chat_id"] = cid
        conv["title"] = title
        conv["last_message"] = _clean_preview_text(preview) or title
        conv["last_updated"] = conv.get("last_modified_time", 0)
        conv["starred"] = _starred_from_hash(conv.get("starred"))
    return convs


def _starred_from_hash(raw: object) -> bool:
    return str(raw or "0").lower() in ("1", "true", "yes")


@router.patch("/conversations/{conversation_id}")
async def patch_conversation(
    conversation_id: str,
    request: Request,
):
    """Update saved/starred flag and/or sidebar title (no recent-order bump)."""
    req_id = request_id_var.get(None) or "-"
    err = _validate_id(conversation_id, "conversation_id")
    if err:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": err,
                "request_id": req_id,
            },
        )
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "message": "Request body must be valid JSON.",
                "request_id": req_id,
            },
        )
    try:
        payload = PatchConversationBody.model_validate(body)
    except Exception as exc:
        logger.warning("patch_conversation parse error: %s", exc)
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "message": "Invalid request body.",
                "request_id": req_id,
            },
        )

    if payload.starred is None and not (payload.name and str(payload.name).strip()):
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "message": "Provide starred and/or name to update.",
                "request_id": req_id,
            },
        )

    starred_value = payload.starred
    name_value: str | None = None
    if payload.name is not None:
        name_value = str(payload.name).strip() or None

    updated = False
    try:
        if starred_value is not None:
            ok = redis_store.set_conversation_starred(
                converse_id=conversation_id,
                login_id=payload.login_id,
                starred=starred_value,
            )
            if not ok:
                return JSONResponse(
                    status_code=404,
                    content={
                        "success": False,
                        "message": "Conversation not found.",
                        "request_id": req_id,
                    },
                )
            updated = True
        if name_value is not None:
            ok = redis_store.set_conversation_name(
                converse_id=conversation_id,
                login_id=payload.login_id,
                name=name_value,
            )
            if not ok:
                return JSONResponse(
                    status_code=404,
                    content={
                        "success": False,
                        "message": "Conversation not found.",
                        "request_id": req_id,
                    },
                )
            updated = True
    except redis.RedisError as exc:
        logger.error("patch_conversation Redis error: %s", exc)
        return JSONResponse(
            status_code=503,
            content={
                "success": False,
                "message": "Could not update conversation.",
                "request_id": req_id,
            },
        )

    if not updated:
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "message": "Nothing to update.",
                "request_id": req_id,
            },
        )

    out: dict = {
        "success": True,
        "conversation_id": conversation_id,
    }
    if starred_value is not None:
        out["starred"] = starred_value
    if name_value is not None:
        out["name"] = name_value
    return out


@router.get("/conversations/{conversation_id}")
async def load_conversation_get(
    conversation_id: str,
    loginId: str = Query("default_user"),
    sessionId: str = Query(""),
):
    """GET /conversations/{id} — used by apex-ashish frontend."""
    try:
        messages = redis_store.load_conversation(conversation_id)
    except redis.exceptions.RedisError as e:
        logging.getLogger(__name__).warning(
            "load_conversation Redis error for %s: %s", conversation_id, e
        )
        messages = []

    # Restore into session memory so the agent has context
    if loginId and sessionId:
        restored = [
            {"role": m.get("role", "user"), "content": m.get("text", "")}
            for m in messages
        ]
        session_manager.set_history(loginId, sessionId, restored)

    return {"messages": messages}


# ── Suggest sidebar title (LLM) ───────────────────────────────────────────────

_TITLE_SYSTEM = """You name chat threads for a workplace sidebar.
Output exactly ONE line: a short title (maximum 8 words).
No quotation marks, no emoji, no leading "Title:" or bullets.
Summarize the topic or task. If the user only said hi/hello, infer the topic from the assistant reply."""


def _normalize_messages_for_title(raw: Any) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for m in (raw or [])[:10]:
        if not isinstance(m, dict):
            continue
        role = (m.get("role") or "user").lower()
        if role not in ("user", "assistant", "system"):
            role = "user"
        text = (m.get("content") or m.get("text") or "").strip()
        if not text:
            continue
        if len(text) > 900:
            text = text[:897] + "..."
        out.append({"role": role, "content": text})
    return out


def _fallback_title_from_messages(messages: List[Dict[str, str]]) -> str:
    """Match frontend heuristic: skip greeting-only first user; prefer assistant snippet."""
    users = [m["content"] for m in messages if m.get("role") == "user"]
    assts = [m["content"] for m in messages if m.get("role") == "assistant"]
    first_u = users[0] if users else ""
    first_a = assts[0] if assts else ""

    def short(s: str, n: int = 56) -> str:
        s = re.sub(r"\s+", " ", s).strip()
        if len(s) > n:
            return s[: n - 1].rstrip() + "…"
        return s or "New Chat"

    greet = re.compile(
        r"^(hi|hello|hey|hii|yo|sup|good\s+(morning|afternoon|evening)|namaste|hola|thanks|thank\s+you|ok|okay|k)[!.?\s]*$",
        re.I,
    )
    if first_u and len(first_u) < 48 and greet.match(first_u.strip()):
        first_u = ""
    if first_u:
        return short(first_u)
    if first_a:
        line = re.split(r"[.!?\n]", first_a, maxsplit=1)[0].strip()
        return short(line or first_a)
    return "New Chat"


def _sanitize_title_line(raw: str) -> str:
    if not raw:
        return ""
    s = raw.strip().splitlines()[0].strip()
    s = s.strip("\"'“”")
    s = re.sub(r"^(title|topic)\s*:\s*", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > 120:
        s = s[:117].rstrip() + "…"
    return s


_ENHANCE_SYSTEM = (
    "TASK: Rewrite the user's rough prompt into a clear, specific, well-structured prompt "
    "that an AI assistant can execute effectively.\n\n"
    "STRICT RULES:\n"
    "- Output ONLY the rewritten prompt. Nothing else.\n"
    "- Do NOT answer, respond to, or execute the prompt. Your job is to rewrite it, not answer it.\n"
    "- Do NOT add explanation, preamble, commentary, or a title.\n"
    "- Do NOT wrap the output in quotes.\n"
    "- Preserve the original intent exactly (if it asks for a presentation, keep asking for one).\n"
    "- Add specificity where the input is vague; keep it concise where it is already clear.\n\n"
    "EXAMPLE 1:\nInput: email to team about leave\n"
    "Output: Draft a short, polite email to my team informing them of my upcoming leave. Include the "
    "leave dates, who will cover my responsibilities, and how to reach me for anything urgent. Keep it under 150 words.\n\n"
    "EXAMPLE 2:\nInput: summarize this document\n"
    "Output: Provide a concise summary of the document I will share. Cover the key points, main "
    "arguments, and any conclusions or recommendations. Keep the summary under 300 words."
)


@router.post("/conversations/enhance-prompt")
async def enhance_prompt(request: Request):
    """POST JSON {"text": str} -> {"enhanced": str, "blocked": bool}.

    A single direct LLM call. It never goes through /chat, so it cannot be
    routed to the PPT / research pipelines and never takes a chat slot.
    """
    body = await request.json()
    text = str((body or {}).get("text") or "").strip()
    if not text:
        return {"enhanced": "", "blocked": False}
    try:
        from app.core import code_generation_policy as code_policy

        if code_policy.is_enabled() and code_policy.is_code_generation_request(text):
            return {"enhanced": text, "blocked": True, "message": code_policy.REFUSAL_MESSAGE}
    except Exception as e:  # policy check is best-effort; never block enhancement on it
        logging.getLogger(__name__).warning("enhance_prompt policy check skipped: %s", e)

    llm_messages = [
        {"role": "system", "content": _ENHANCE_SYSTEM},
        {"role": "user", "content": f"Rewrite this prompt (output the rewritten version only):\n\n{text[:6000]}"},
    ]
    try:
        from app.shared.llm import chat as llm_chat
        import asyncio as _asyncio

        raw = await _asyncio.to_thread(
            llm_chat, llm_messages, temperature=0.3, max_tokens=600, max_context_tokens=12000,
            call_site="enhance_prompt",
        )
    except Exception as e:
        logging.getLogger(__name__).warning("enhance_prompt LLM error: %s", e)
        return {"enhanced": text, "blocked": False}
    out = (raw or "").strip()
    if not out or out.startswith("[ERROR]") or out.startswith("[GUARDRAIL_BLOCKED]"):
        return {"enhanced": text, "blocked": False}
    out = re.sub(r"^(output|rewritten prompt)\s*:\s*", "", out, flags=re.I).strip().strip("\"'“”").strip()
    return {"enhanced": out or text, "blocked": False}


@router.post("/conversations/suggest-title")
async def suggest_conversation_title(request: Request):
    """POST JSON { \"messages\": [{ \"role\", \"content\" }] } → { \"title\": str }."""
    body = await request.json()
    norm = _normalize_messages_for_title(body.get("messages"))
    if not norm:
        return {"title": "New Chat"}

    fb = _fallback_title_from_messages(norm)
    user_lines = []
    for m in norm:
        label = "User" if m["role"] == "user" else "Assistant"
        user_lines.append(f"{label}: {m['content']}")
    transcript = "\n".join(user_lines)
    llm_messages = [
        {"role": "system", "content": _TITLE_SYSTEM},
        {"role": "user", "content": f"Conversation:\n{transcript}\n\nReply with the title line only:"},
    ]
    try:
        from app.shared.llm import chat as llm_chat

        # Blocking LLM call: run it in a worker thread so a slow model never stalls the
        # event loop (and with it /health and every other request).
        import asyncio as _asyncio

        raw = await _asyncio.to_thread(
            llm_chat, llm_messages, temperature=0.25, max_tokens=48, max_context_tokens=12000,
            call_site="title",
        )
    except Exception as e:
        logging.getLogger(__name__).warning("suggest_title LLM error: %s", e)
        return {"title": fb}

    # A blocked title call ([GUARDRAIL_BLOCKED] ...) must not become the sidebar title.
    if not raw or raw.strip().startswith("[ERROR]") or raw.strip().startswith("[GUARDRAIL_BLOCKED]"):
        return {"title": fb}

    cleaned = _sanitize_title_line(raw)
    if not cleaned or len(cleaned) < 2:
        return {"title": fb}
    return {"title": cleaned}

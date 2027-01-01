# APEX (NSE GPT) — Codebase Map

> **Read this before making any code change.** Update it in the same change when you add,
> move or remove a module, route, bubble or feature flag. Last full survey: 2026-12-18.

> **Layout changed (refactor, 2026-12-22).** Sections 1–4 still use the old paths in places. Translate them with this table;
> `docs/ARCHITECTURE.md` describes the current layout.
>
> | Old path | New path |
> |---|---|
> | `apex_backend/src/apex_backend/` (run from `apex_backend/src`) | `apex_backend/app/` (run from `apex_backend`, `uvicorn app.main:app`) |
> | `apex_backend.*` imports | `app.*` imports |
> | `main.py` router list | `app/api/router.py::include_routers` |
> | `config/` | `app/core/config/` |
> | `libs/llm`, `libs/file_parsers.py` | `app/shared/llm`, `app/shared/parsers/file_parsers.py` |
> | `episodic_memory/` | `app/features/memory/` |
> | `chat/` | `app/features/chat/` |
> | `src/apex_backend/tests/` | `apex_backend/tests/` |
> | frontend `components/<Feature>/` | `features/<feature-name>/` (e.g. `features/chat/WelcomeScreen.tsx`) |
> | frontend `lib/jwt.ts`, `lib/api-client.ts`, `lib/backend-url.ts` | `lib/auth/jwt.ts`, `lib/api/api-client.ts`, `lib/api/backend-url.ts` |
> | WelcomeScreen mode tables (labels, icons, `FEATURE_LIST`) | `features/chat/welcome-screen/modes.tsx` |

APEX is NSE's internal AI assistant ("NSE GPT"): a chat app with file analysis (PDF / Excel /
Word / email / images), PPT and meeting-minutes generation, deep research, episodic memory,
MCP connectors (NSE data + user-added servers), and a skills/agents marketplace.

```
gptv/
├── apex_backend/                  Python 3 · FastAPI · Redis · Oracle · Qdrant
│   ├── llm.env                    ← ALL backend config (gitignored; APEX_ENV_FILE overrides path)
│   ├── src/apex_backend/          ← the package (run from apex_backend/src)
│   ├── local_services/            stand-alone mock services (pdf_summarizer)
│   ├── scripts/episodic_memory/   Oracle DDL (02_oracle_schema.sql)
│   ├── tests/                     PPT pipeline tests
│   └── pytest.ini                 testpaths = src/apex_backend/tests
└── apex_frontend/apex_source_code/  Next.js (App Router, webpack) · React · Tailwind · shadcn/radix
    ├── CLAUDE.md / AGENTS.md      "this is NOT the Next.js you know" → read node_modules/next/dist/docs
    └── .env.local                 frontend config (gitignored)
```

---

## 1. Request flow (the main chat path)

```
Browser ── ChatInput / WelcomeScreen (bubble → hint, mode, detailed, ppt_options)
   │  lib/api-client.ts
   ▼
Next.js  app/api/chat/route.ts  (proxy; helpdesk goes to APEX_HELPDESK_QA_BASE)
   │  POST {backend}/chat           → returns {request_id, status:"processing"}
   │  GET  {backend}/chat/stream/{id}  (SSE)  | /ws/chat/{id} | /chat/result/{id} (poll)
   ▼
FastAPI  chat/endpoints.py::chat_endpoint
   ├─ instruction.py::_parse_frontend_body   (frontend body → models.ChatInstruction)
   ├─ admission.py   JWT identity, per-user / global in-flight slots, stream ACL
   ├─ redis_store.register_or_get_inflight_turn  (dedupe retries)
   └─ threading.Thread → chat/agent_thread.py::_run_agent_thread   (+ watchdog, APEX_AGENT_TIMEOUT_S)
            │  events pushed via chat/streaming.py::RedisStreamProxy → Redis list → SSE
            ├─ code_generation_policy (refuse code requests if APEX_BLOCK_CODE_GENERATION)
            ├─ libs/agent/intent_prompts.py  hint → extra system prompt
            ├─ chat/memory_integration.py    episodic memory + past-context offer
            ├─ ROUTING (≈ line 450):
            │    use_knowledge_base → features/knowledge_base/service.py (hint "knowledge base" + flag; first branch)
            │    use_ppt         → services/orchestrators/ppt.py → libs/apex_ppt/pipeline.py
            │    use_mom         → services/orchestrators/mom.py
            │    use_pdf_summary → features/pdf_summarizer (external service)
            │    use_research    → services/orchestrators/research.py (mode=="research" or detailed)
            │    helpdesk        → chat/helpdesk.py (APEX_HELPDESK_QA_*)
            │    else            → libs/agent/core.py::run_agent  (ReAct loop + tools) / run_direct_chat
            └─ streaming.py::_emit_agent_result → artifacts in libs/storage/artifact_store
```

Event tuples on the proxy: `("answer"|"delta"|"research_phase"|..., payload)`; `None` = end of stream.

---

## 2. Backend — `apex_backend/src/apex_backend/`

| Path | What it is |
|---|---|
| `main.py` | **App assembly.** Loads `llm.env`, logging, middleware (RequestId → CacheControl → CORS → JWT), lifespan (episodic memory, `/memory/*` router, spellchecker), includes **every router** (most mounted twice: root and `/apex-backend`), `/artifacts/{id}` download. New routers get registered here. |
| `api/application.py` | lazy `create_app()` for tests. |
| `api/v1/endpoints/*.py` | Thin HTTP routers: `health` (/health,/ready), `upload` (/infra/uploadfile), `conversations` (save/list/load/delete), `tts`, `audit`, `feedback`, `spell`, `email` (/email/send…), `feature_audit`, `ticker`, `generation` (/generate-excel/word/pdf…), `diff`, `ppt_templates` (/ppt/templates), `mcp` (/mcp/tools, connectors, settings), `image_generation` (/image-generation/status, /generate), `document_parser` (proxy to OCR_SERVICE_URL), `test`. `chat.py` is empty — chat lives in `chat/`. |
| `api/v1/router.py` | aggregate router (not used by `main.py`). |
| `api/deps.py` | FastAPI deps: settings, request id, bearer payload. |
| `config/settings.py` | pydantic `Settings` for core `APEX_*` vars (`get_settings()` cached). |
| `config/env_bootstrap.py` | `load_monorepo_env()` → parses `apex_backend/llm.env` into `os.environ`. |
| `models.py` | Pydantic models: `ChatInstruction`, `Message`, `ContentKey`, `PptOptions`, conversation bodies. |
| `chat/` | Chat pipeline (see §1). `agent_thread.py` (1k lines) is where per-turn routing happens. |
| `libs/agent/core.py` | **Agent brain (2.7k lines).** `run_agent` (ReAct, `MAX_ITERATIONS=12`), `run_direct_chat`, system prompt, MCP/NSE query detection, map-reduce for long inputs, grounding verify/repair, follow-ups. |
| `libs/agent/intent_prompts.py` | Bubble hint → system instruction. **Keep in sync with frontend `lib/intent-prompts.ts`.** |
| `libs/tools/` | Agent tools. `registry.py`: `@tool(name, category, description, parameters)` decorator → `TOOLS`; `get_enabled_tools()` enables by category (pdf/excel/word/csv/code/html/email only when such files are attached; general/mcp always; memory when available). Modules: `pdf.py`, `excel.py`, `financial.py` (bhavcopy), `general.py` (list_files, search_all, compare_files, NSE BOD/CXO), `memory.py` (search_past_conversations). `store.py` = `FileStore` (per-turn attached files). New tool modules must be imported in `libs/tools/__init__.py`. |
| `libs/llm/client.py` | OpenAI-compatible LLM client (`chat`, `stream_chat`, `summarize_images`), key rotation, rate limiting, circuit breaker, token budget. Env: `LLM_*`, `VLM_*`, `IMAGE_LLM_*`, `GROQ_*`. |
| `libs/apex_ppt/` | Main PPT pipeline (intent → context → planner → content → renderer → QA). Entry `pipeline.run_pipeline`. Env `APEX_PPT_*`, `NSE_PPT_*`, `PPT_DESIGN_*`. |
| `libs/pdf/`, `libs/ppt/`, `libs/file_parsers.py`, `libs/code_parsers.py` | PDF generation/tools, PPT design, file → text parsing. |
| `libs/image_generation/client.py` | Image gen provider (stub / pollinations / OpenAI-style). Env `IMAGE_GEN_*`. |
| `libs/storage/artifact_store.py` | Generated files (TTL `APEX_ARTIFACT_TTL_SECONDS`), served at `/artifacts/{id}`. |
| `libs/paths.py` | Resolve `resources/`, `pptx_templates/`, repo root. |
| `services/orchestrators/` | `ppt.py` (bridge to libs/apex_ppt + legacy helpers), `mom.py` (meeting minutes), `research.py` (deep research). |
| `services/email/`, `services/diff_service.py` | Email via splitter API; text diff. |
| `features/` | **Self-contained, flag-gated features (the pattern to copy — see §5).** `pdf_summarizer/` (`PDF_SUMMARIZER_ENABLED`, external service), `ppt_creator/` (`PPT_CREATOR_ENABLED`, governance-deck generator with own router/jobs/planner), `knowledge_base/` (`KNOWLEDGE_BASE_ENABLED`, NSE circulars RAG on Qdrant — see below), `image_studio_sso/` (`IMAGE_GEN_SSO_ENABLED`, sign-in link to the Image Studio — see below). |
| `episodic_memory/` | Long-term memory: user profile summary, conversation summaries, past-turn search. Redis (hot) + Oracle (durable, retry queue) + Qdrant (vectors) + embeddings service. `config.py` = many `*_ENABLED` flags; `memory_manager.py` lifecycle; `api_routes.py` → `/memory/*`. Degrades gracefully if services are down. |
| `mcp/` | `mcp_server.py` (in-process NSE FastMCP server, `scrapper/bod.py`), `mcp_client.py`, `remote.py` (user-added MCP servers, SSRF guard `APEX_MCP_ALLOWED_NETWORKS`), `registry.py` (per-user connectors JSON). |
| `infrastructure/redis_store.py` | Conversations, session history, chat result, chat stream lists, in-flight dedupe, temporary-chat mode, dynamic TTLs. Retry + circuit breaker. |
| `infrastructure/session_manager.py` | per-session state. |
| `addons/auth/` | `auth_middleware.py` (JWT gate, `APEX_JWT_AUTH_ENABLED`, exempt paths), `jwt_auth.py`, `user_validation.py` (IDAM Oracle check). |
| `addons/marketplace/` | Agents/skills marketplace (Oracle + Redis + file storage). Mounted at `/marketplace` and root. Lots of one-off fix/migration scripts in the folder. |
| `core/` | `audit/` (audit log, DB feature-access audit), `logging/` (structured JSON logging, api_logger), `middleware/`, `code_generation_policy.py`, `guardrail_blocks.py`. |
| `spell/` | SymSpell spellchecker (warmed at startup). |
| `workers/mailer/` | Background log ingestion / report mailer schedulers (separate processes). |
| `compat/` | **Thin re-export shims** for legacy flat imports (`llm_client`, `apex_ppt`, `universal_agent`…). Never add logic here; tests enforce ≤12 lines/file. Never import legacy flat names inside the package. |
| `scripts/` | Ops/migration/one-off scripts (`ops/`, `restructure_*`, `export_openapi.py`, `mint_apex_jwt.py`). |
| `resources/pptx_templates/` | PPT masters, design JSON, NSE logo. |
| `tests/` | pytest (smoke/layout governance, conversation summary, profile identity, code policy). `tests/contract/openapi.json` = API contract snapshot. |

**Run:** `cd apex_backend/src && python -m apex_backend.main` (port `APEX_PORT`, default 5001; reload `APEX_RELOAD`).
**Test:** `cd apex_backend && pytest` (`-m "not slow"` to skip slow).

### Knowledge Base — `apex_backend/app/features/knowledge_base/` (`KNOWLEDGE_BASE_ENABLED`, default off)
Answers questions from NSE circulars only while the **Knowledge Base** bubble is selected (hint `"knowledge base"`).
Reuses existing keys/clients: `QDRANT_URL`/`QDRANT_API_KEY` (collections `knowledge_base`, `knowledge_base_registry`),
`EMBEDDINGS_*` via `app/features/memory/stores/embeddings_client.py`, `LLM_*` via `app/shared/llm/client.py`; new generic `RERANK_SERVICE_URL`/`RERANK_MODEL`/`RERANK_API_KEY`.
NSE requests (`api.py`, `downloader.py`) alone go through `NSE_PROXY_HOST`/`NSE_PROXY_PORT` when both are set.

| Path | Role |
|---|---|
| `config.py`, `intent.py` | settings read at call time; `wants_knowledge_base(hint)` (the only import `agent_thread.py` does up front) |
| `router.py` | `GET /knowledge-base/status`, `GET /knowledge-base/stats` (mounted only when on, both prefixes) |
| `service.py` | `run_chat_turn`: follow-up rewrite → retrieve → one streamed answer + Sources |
| `retrieval.py`, `prompts.py` | circular number → whole circular + annexures; date/department → listing; else hybrid (dense + BM25 sparse, RRF) → rerank → neighbour chunks |
| `store/qdrant_store.py`, `store/registry.py` | Qdrant collection (named `dense` + `sparse` vectors, payload indexes, uuid5 ids); per-document registry (dedupe, hashes, retries, last sync) |
| `models/` | `embeddings.py` (adapter over EmbeddingsClient), `sparse.py` (local BM25 vectors), `reranker.py` |
| `sources/nse_circulars/` | `api.py` (nseindia `/api/circulars`), `downloader.py` (domain allowlist, size caps, safe ZIP), `extractor.py` (reuses `app/shared/parsers/file_parsers.py`) |
| `ingest/` | `chunker.py`, `pipeline.py` (dedupe → download → hash → extract → chunk → embed → replace), `sync.py` (CLI + lock) |

**Sync:** `cd apex_backend && python -m app.features.knowledge_base.ingest.sync [--from DD-MM-YYYY --to DD-MM-YYYY --force --limit N]`.
First run = last `KNOWLEDGE_BASE_INITIAL_DAYS` (7); later runs resume from the last success minus `KNOWLEDGE_BASE_OVERLAP_DAYS`. Old circulars are never deleted.
Daily schedule example: `apex_backend/scripts/knowledge_base/kb-sync.{service,timer}`; env keys: `scripts/knowledge_base/knowledge_base_env.example`.
Text limits come from `app/shared/parsers/file_parsers.py` (`MAX_TOTAL_CHARS` 80k per file, 100 rows per sheet).

### Image Studio sign-in — `apex_backend/app/features/image_studio_sso/` (`IMAGE_GEN_SSO_ENABLED`, default off)
Lets the **Image generation** bubble open the separate NSE Image Studio already signed in, skipping its login page.
APEX makes a signed one-time token (itsdangerous, salt `apex-image-studio-handoff`, good for 60 s); the Studio's
`GET /api/auth/apex-handoff?t=` checks it and signs in the shared account set in the **Studio's** env
(`STUDIO_AUTO_LOGIN_USERNAME`/`_PASSWORD`). APEX never holds that password.
Keys (same values on every APEX server): `IMAGE_GEN_SSO_SECRET` (≥ 32 chars, equal to the Studio's
`STUDIO_APEX_HANDOFF_SECRET`), optional `IMAGE_GEN_SSO_URL` (default: origin of `IMAGE_GEN_REDIRECT_URL` + `/api/auth/apex-handoff`).
Values are read live from the env files like `IMAGE_GEN_REDIRECT_URL` (`image_generation/api.py::live_env_value`); the route is mounted at start-up only when the flag is on.

| Path | Role |
|---|---|
| `config.py` | settings read at call time; `sso_ready()` = route mounted and settings complete |
| `__init__.py` | `mount(app)` — the guarded entry point `app/api/router.py` calls |
| `router.py` | `POST /image-generation/launch` → `{url}` (both prefixes). Always needs a valid APEX JWT, even with `APEX_JWT_AUTH_ENABLED` off; 404 when not configured; `Cache-Control: no-store`; logs nothing |
| `handoff_token.py` | `make_token` / `launch_url` (imports itsdangerous lazily) |

`GET /image-generation/status` gains `"sso": bool`. Tests: `apex_backend/tests/test_image_studio_sso.py`.
Frontend: `app/api/image-generation/launch/route.ts` (JWT proxy, `no-store`) and `features/image-studio-sso/launch.ts`.
`WelcomeScreen.tsx::openImageGeneration` opens a blank tab inside the click, asks for the link, and falls back to
`IMAGE_GEN_REDIRECT_URL` when no link comes back. With `"sso": false` the bubble behaves exactly as before.
Locally the backend's `APEX_JWT_SECRET` must equal the frontend's `JWT_SECRET`: this route checks the JWT even with auth off.

### One consent per conversation — `apex_backend/app/features/memory/search/conversation_consent.py` (`PAST_CONTEXT_CONVERSATION_CONSENT_ENABLED`, default off)
Whether a chat turn may use the user's earlier chats. The profile (user summary) and the current chat come first and never need consent.
Otherwise the AI asks at most once per conversation; "yes" = on for the whole conversation, "no"/ignored = off, and only the user switches it afterwards ("check our old chats", "stop using old chats").
Earlier chats are found by meaning (`MemoryManager.find_past_chats_by_meaning`: Qdrant summaries + messages; latest summaries when Qdrant is down), then one short LLM check decides. A chosen chat goes in as its summary plus its raw messages closest to the question (`load_past_chat_details`, `past_chat_details.py`: Redis first, Oracle when Redis lacks part of the chat). The chats used last (`past_ctx:in_use:…`) are offered to the check again on the next messages, so follow-ups ("what did I do there?") keep their subject; of a long summary the check sees the part closest to the question. `PAST_RULE` (every plain-chat turn) forbids inventing what the user did. Normal chat and file questions only (`agent_thread.py::_earlier_chats_allowed`).
Off: `past_context.py` handles consent per offer, as before. Needs `PAST_CONTEXT_OFFER_ENABLED`. Tuning: `PAST_CONTEXT_MIN_SIMILARITY` (0.45), `PAST_CONTEXT_ASK_SIMILARITY` (0.50), `PAST_CONTEXT_MAX_CANDIDATES`, `PAST_CONTEXT_DETAIL_MAX_CHARS` (8000), `PAST_CONTEXT_CHOICE_TTL_S`.
Tests: `tests/test_conversation_consent.py`; against the real models: `CONSENT_LIVE_TESTS=1 pytest tests/test_conversation_consent_live.py` (run it after changing the LLM, the embedding model or `CHECK_PROMPT`).

### Reliable recall — `apex_backend/app/features/memory/recall/` (`PAST_CONTEXT_RELIABLE_RECALL_ENABLED`, default off)
Finds the earlier chat that holds the answer even when failed attempts to recall it are stored. Those are closer to the repeated question than the real chat, and shown next to it they make the one joint LLM check pick nothing. Extends the consent flow above (needs `PAST_CONTEXT_CONVERSATION_CONSENT_ENABLED`); the consent rules stay the same.

| File | Role |
|---|---|
| `service.py` | `find_answers` judges each chat on its own (the answer must be copied from the chat and add to the question); `refers_to_past` / `about_the_user` decide when that is worth the calls; `FailedAttempts` (Redis `past_ctx:failed_recall:{login}`, hashes only) ranks failed attempts last, never removes them |
| `prompt.py` | the judge prompt; notes that make the answer say "not found" or "switched off" instead of "I have no access" |

Entry points: `conversation_consent.py::finish_turn` (`Services.recall`, None when off), `chat_hooks.py::_conversation_consent_services`, `retrieval.py::find_past_chats_by_meaning` (16 chats instead of 5) and `find_past_chats_by_keywords` (Redis/Oracle messages when the vector search has no answer). Also on: earlier chats are only switched off by a message with a word such as "stop" or "don't".
Cost: about 4 short LLM calls for a question about the user's past instead of 1, at most 38 when nothing is found; none extra for ordinary questions.
Tests: `tests/test_reliable_recall.py`; real models: `CONSENT_LIVE_TESTS=1 pytest -s tests/test_reliable_recall_live.py` (run it after changing the LLM, the embedding model or a recall prompt).

### Smart profile update — `apex_backend/app/features/memory/profile_update/` (`PROFILE_SMART_UPDATE_ENABLED`, default off)
How the user profile (`EM_USER_SUMMARY`) follows new information. The model only lists facts from the user's message; the code decides whether to fill, replace, add or remove. It replaces the add/set/remove/move flow of `summaries/user_summary.py`, which drops a correction when the model picks the wrong operation or finds nothing.

| File | Role |
|---|---|
| `prompt.py` | short system prompt generated from `summary_registry` (must stay under 8,192 chars: the LLM client cuts a system prompt to half of `LLM_MAX_TOKENS`) |
| `facts.py` | checks against the user's own words; refuses guesses, plans, questions, one-off requests, facts about others |
| `rules.py` | pure save rules per field type, job change (old company and title go to `employment_history`, job details are cleared), merging the two fact sources |
| `service.py` | one turn: model call, one repair request, facts of the per-turn extraction as second source, save (Redis transaction or Oracle) |

The switch is `profile_smart_update_enabled()` in `memory/config.py`. A replaced value keeps no history. Entry points: `UserSummaryService.update_from_turn`, `ingest.py::_process_ingest` (the update runs after the extraction), `chat_hooks.py::_ingest_turn_sync` (passes the previous exchange, so "yes" and "her name is ..." make sense).
Log line per turn: `[PROFILE_UPDATE] ... outcomes=[path:code] refused={path:reason}`, never values. Tests: `tests/test_profile_smart_update.py`.

**Deleting a chat** (always on, no flag) also removes its memory copies: `/delete-conversation` → `memory/service/deletion.py::forget_conversation` (Redis, Qdrant, Oracle with retry). Deleted ids stay in Redis `memdeleted:{login}` so leftovers are never read. Profile facts are kept.

### External dependencies (all configured in `llm.env`)
LLM (OpenAI-compatible: on-prem vLLM/Qwen, Ollama, Groq) · VLM · Redis (required for chat — `/chat` returns 503 without it) ·
Oracle (audit, feedback, memory, marketplace, IDAM) · Qdrant + embeddings service (memory, knowledge base) · reranker (knowledge base) · nseindia.com (knowledge base sync only) · OCR service · PDF summarizer service ·
Helpdesk QA service · email splitter API · image-gen provider.

---

## 3. Frontend — `apex_frontend/apex_source_code/`

| Path | What it is |
|---|---|
| `app/page.tsx` | Main chat page. Other pages: `pdf-summary`, `document-parser`, `image-ocr`, `helpdesk-chatbot`, `regulatory-*`, `text-difference`, `marketplace/*`, `login`, `ldap-login`. |
| `app/api/**/route.ts` | **BFF proxy layer** — browser only talks to Next; these forward to the FastAPI backend (`lib/backend-url.ts::resolveApexBackendBaseUrl`) with JWT. Notable: `chat`, `chat/stream/[requestId]`, `chat/result/[requestId]`, `upload`, `conversations`, `mcp/*`, `image-generation/*`, `knowledge-base/status`, `document-parser/[...path]`, `ppt/templates`, `agents-marketplace/*`, `skills-marketplace/*`, auth (`auth/ldap/*`, `auth/saml/*`, `jwt`), `user/features` (IDAM). |
| `components/WelcomeScreen.tsx` | (2.4k lines) chat shell + **bubble grid** (≈ line 1925: `{ mode, label, tooltip }` list), send logic, PPT wizard hand-off, image-gen link. |
| `components/ChatInput.tsx` | Composer; maps selected bubble `mode` → backend `hint` (≈ lines 700–770) and per-mode file-type validation. |
| `components/ChatMessage.tsx`, `ChatArea.tsx` | Message rendering, artifacts, follow-ups. |
| `components/Header.tsx`, `Sidebar.tsx` | Feature menu (IDAM-gated), conversation list. |
| `components/KnowledgeBase/useKnowledgeBaseStatus.ts` + `app/api/knowledge-base/status/route.ts` | Knowledge Base bubble visibility (backend flag; hidden on 404/error). |
| `features/presentation/` (Presentation: `ThemePicker` + `LayoutStyleSelect` next to the bubble pick the theme and layout for a new deck or change an open deck's theme; `PresentationWizard`, `TemplateCarousel`), `MCPConnectorModal.tsx`, `ImageGenerationModal.tsx`, `DocumentParser/`, `RegulatoryDocument/` | Feature UIs. `components/ui/` = shadcn primitives. |
| `lib/api-client.ts` | Client calls to the Next API routes (chat send, stream, conversations…). |
| `lib/chat-stream-handler.ts`, `chat-routing.ts`, `chat-types.ts`, `chat-storage.ts` | Stream parsing, mode/detailed normalisation, types, local storage. |
| `lib/intent-prompts.ts` | Mirror of backend `intent_prompts.py`. |
| `lib/config.ts` + `config/settings.yaml` | UI config (env vars override YAML). |
| `lib/idam-feature-access.ts`, `lib/feature-visibility.ts`, `components/FeatureRouteGuard.tsx` | Per-user feature access from IDAM `AUM_FEATURE_OPTIONS`. `UNIVERSAL_FEATURE_IDS` always visible; Helpdesk Chatbot and Marketplace only when IDAM responds and `AUM_FEATURE_OPTIONS` lists them (fail closed; API routes too via `lib/server/require-feature.ts`). |
| `lib/traffic-control*.ts`, `high-traffic-handler.ts` | Client/server rate limiting & circuit breaker (`RATE_LIMIT_*`, `CIRCUIT_BREAKER_*`). |
| `lib/saml*.ts`, `lib/ldap/`, `lib/jwt*.ts`, `actions/` | Auth (SAML / LDAP / JWT). |
| `lib/server/jwt-subject.ts` | Signed-in user (LDAP session cookie, else proxy header) → backend token `sub`; must equal the `user` sent to `/chat`. |
| `hooks/`, `context/TemporaryChatContext.tsx` | React hooks, temporary-chat context. |

**Run:** `npm run dev` · **Build:** `npm run build` · **Lint:** `npm run lint`.

---

## 4. Gotchas / known debt

- **Dead / duplicate files — don't edit by mistake:** `ChatInput_1.tsx`, `ChatInput_notworking.tsx`, `ChatInput_fixed.txt`, `Header1.tsx`, `Header2.tsx`, `Header_notworking.tsx`, `Sidebarbk.tsx`, `app/page2.tsx`, `app/marketplace/page1.tsx`, `lib/api-clientbk1.ts`, `**/route1.ts`, `**/route_1.ts`, `**/route_2306.ts`, `middleware1.ts`, three `next.config.*` and two `postcss.config.*`, `server.js`/`server.ts`, duplicated `app/api/agents-marketplace/agents-marketplace/*`. Check which one is actually imported before editing.
- `chat/endpoints.py` imports `.audit_log` which doesn't exist → audit call always silently skipped.
- `chat/admission.py`, `streaming.py`, `agent_thread.py` share a copy-pasted import header; many imports are unused.
- Routers are mounted **twice** (root and `/apex-backend` prefix). A new router usually needs both.
- `NEXT_PUBLIC_*` env vars are **baked in at build time** → toggling them needs a rebuild. Prefer backend-driven flags (§5).
- Frontend bubble `mode` strings (lower-case, e.g. `"pdf summary"`) ≠ backend `hint` strings in some cases (e.g. Meeting Notes → `CONTROL_KEY-mom|request_type-bubble`). Mapping lives in `ChatInput.tsx`.
- Agent runs in a **thread**, not async — use sync code (or `asyncio.run` carefully) inside tools/orchestrators.
- Never log message text / file names (PII) — existing code is deliberate about this.
- `marketplace` init is currently skipped in lifespan.
- `core/request_id.py` imports `apex_backend.user_feature_db_logger`, which doesn't exist.
- `requirements.txt` uses CRLF line endings and omits `markdown` (needed at import time).
- Pre-existing test failures (same on a clean checkout): PPT layout/autoflow/render-QA tests, `test_mcp_*` (needs `mcp<2`), `test_ppt_wizard` (needs `FEEDBACK_DATABASE_URL`).

---

## 5. Feature-flag convention (MANDATORY for every new feature)

Every new feature must be **modular and switchable on/off from env**, with **default OFF**,
and the app must behave exactly as before when it is off.

**Backend**
1. Put the feature in its own package: `apex_backend/app/features/<feature_name>/`
   with `__init__.py`, `config.py`, and as needed `router.py`, `service.py`, `client.py`.
2. `config.py` reads env **at call time** (copy `features/pdf_summarizer/config.py`):
   ```python
   def get_<feature>_settings() -> <Feature>Settings:
       return <Feature>Settings(enabled=_env_bool("<FEATURE>_ENABLED", False), ...)
   ```
   Flag name: `<FEATURE>_ENABLED` (truthy = `1/true/yes/on`). Other keys share the `<FEATURE>_` prefix.
3. Wire it in with **one guarded hook per integration point**, nothing else touched:
   - Router → in `app/api/router.py::include_routers`, `try: import … except ImportError` and `if settings.enabled: app.include_router(...)` (copy the PPT Creator block).
   - Chat routing → in `app/features/chat/agent_thread.py`, `use_<feature> = settings.enabled and <intent check>`; branch only when true.
   - Agent tool → register in its own module, and gate in `libs/tools/registry.get_enabled_tools` on the flag.
   - Prompt → `intent_prompts.py` returns the instruction only when enabled.
4. Expose `GET /<feature>/status` → `{"enabled": bool, "configured": bool}` so the UI can decide (pattern: `/image-generation/status`).
5. When disabled: routes not mounted (404), tools not offered, bubble hidden; no import-time side effects, no external calls.
6. Document every new key in `llm.env` (with a comment, default off) and in this map (§6).

**Frontend**
- Fetch the backend status endpoint through a Next API route and **hide** the bubble / menu item / page when `enabled` is false (runtime toggle — no rebuild). Use `NEXT_PUBLIC_*` flags only for build-time-only UI.
- Keep feature UI in its own folder (`features/<feature-name>/…`, e.g. `features/knowledge-base/`); the only edits to shared files (`features/chat/WelcomeScreen.tsx`, `features/chat/welcome-screen/modes.tsx`, `features/chat/ChatInput.tsx`) are the guarded entry points.

**Tests:** add a test that the feature is inert when the flag is off, and works when on.

---

## 6. Feature flags in place today

| Flag | Default | Effect |
|---|---|---|
| `PPT_CREATOR_ENABLED` | off | mounts `features/ppt_creator` router |
| `PDF_SUMMARIZER_ENABLED` (+ `PDF_SUMMARIZER_BASE_URL`) | off | PDF Summary via external service |
| `KNOWLEDGE_BASE_ENABLED` (+ `QDRANT_URL`, `EMBEDDINGS_*`, `RERANK_*`, `KNOWLEDGE_BASE_*` tuning) | off | Knowledge Base bubble, `/knowledge-base/*` routes, chat routing, sync CLI |
| `APEX_BLOCK_CODE_GENERATION` | **on** | refuse code generation everywhere |
| `APEX_JWT_AUTH_ENABLED` | on | JWT gate middleware |
| `APEX_AUDIT_ENABLED`, `FEATURE_AUDIT_ENABLED` | – | audit logging |
| `SEMANTIC_SEARCH_ENABLED` | on | episodic memory master switch |
| `SUMMARY_ENABLED`, `SUMMARY_HYBRID_ENABLED`, `CONVERSATION_SUMMARY_HYBRID_ENABLED`, `RAW_TURN_SEARCH_ENABLED`, `PAST_CONTEXT_OFFER_ENABLED`, `MEMORY_*_ENABLED`, `DEGRADATION_ENABLED` | mixed | memory sub-features (`episodic_memory/config.py`) |
| `PAST_CONTEXT_CONVERSATION_CONSENT_ENABLED` (+ `PAST_CONTEXT_MIN_SIMILARITY`, `PAST_CONTEXT_ASK_SIMILARITY`) | off | one consent per conversation for earlier chats, profile first, search by meaning |
| `PAST_CONTEXT_RELIABLE_RECALL_ENABLED` | off | finds the right earlier chat despite stored failed attempts (`memory/recall/`); needs the consent flag above |
| `PROFILE_SMART_UPDATE_ENABLED` | off | profile updates: the model reports facts, the code decides how to save them (`memory/profile_update/`) |
| `LLM_CIRCUIT_BREAKER_ENABLED` | – | LLM client breaker |
| `IMAGE_GEN_STUB`, `IMAGE_GEN_REDIRECT_URL` | – | image gen stub / external link for the bubble |
| `IMAGE_GEN_SSO_ENABLED` (+ `IMAGE_GEN_SSO_SECRET`, `IMAGE_GEN_SSO_URL`) | off | `POST /image-generation/launch`, `sso` in `/image-generation/status`: bubble opens the Image Studio signed in |
| `TICKER_ORACLE_ENABLED`, `NSE_PPT_ENABLED`, `APEX_TTL_CONFIG_ENABLED` | – | ticker from Oracle, NSE PPT theme, dynamic TTLs |
| `APEX_DEV_TRUST_BODY_USER_FOR_PROFILE` | off | dev-only: trust body user when auth off |
| Frontend: `GRACEFUL_DEGRADATION_ENABLED`, `LDAP_LOGIN_BYPASS`, `NEXT_PUBLIC_AUTO_START_TOUR`, `NEXT_PUBLIC_AUTO_SHOW_FEEDBACK_POPUP` | – | UI behaviours |

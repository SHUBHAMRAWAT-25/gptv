# APEX (NSE GPT) — instructions for Claude

## Before any code change
1. **Read `docs/ARCHITECTURE.md` and `CODEBASE_MAP.md`** (repo root) and locate the modules involved. Check the
   "Gotchas" section so you don't edit a dead duplicate file.
2. If the change adds, moves or removes a module, route, bubble, env key or feature flag,
   **update `CODEBASE_MAP.md` in the same change**.

## Every new feature must be modular and switchable
- Lives in its own package (`apex_backend/app/features/<name>/`, frontend
  `features/<feature-name>/`), touching shared files only at small guarded entry points.
- Has an env on/off switch `<FEATURE>_ENABLED` in `apex_backend/llm.env`, **default OFF**,
  read at call time. With the flag off, the app behaves exactly as before: no routes mounted,
  no tools offered, no UI shown, no external calls, no import-time side effects.
- UI visibility is driven by a backend `/<feature>/status` endpoint (runtime toggle, no rebuild).
- Full recipe: `CODEBASE_MAP.md` §5. Register the new flag in §6.

## Conventions
- Backend runs from `apex_backend` (`python -m uvicorn app.main:app --port 5001`); tests: `cd apex_backend && pytest`.
- Use package imports from `app.` (`app.core...`, `app.shared...`, `app.features...`).
- Never log message text, file names or other PII.
- Frontend: Next.js with breaking changes — follow `apex_frontend/apex_source_code/AGENTS.md`.

# Sidebar thread actions (⋮ menu)

## Goal

Extend the existing chat actions menu (export, save/unsave) with **rename** and **delete** for Redis-backed threads and imported chats, without changing production behavior when local-only flags are off.

## UX

| Action | UI | Behavior |
|--------|-----|----------|
| Rename | Dialog + text field | Updates display title only; does not bump “recent” order |
| Save / Unsave | Existing items | `PATCH` `starred` (unchanged) |
| Delete | Confirm alert | Removes thread from Redis (or localStorage for imports); starts new chat if the deleted thread was open |

Disabled while **temporary chat** is on (same as save).

## API

- **Rename (server threads):** `PATCH /api/conversations/:id` → backend `PATCH /conversations/:id` with `{ login_id, name }` → `redis_store.set_conversation_name`.
- **Save (existing):** same route with `{ login_id, starred }`.
- **Delete (existing):** `DELETE /api/conversations/:id` → `POST /delete-conversation`.
- **Imported:** rename/delete in `localStorage` via `imported-chat-storage`.

## Events

- `chatUpdated` — sidebar list refresh (existing).
- `apexChatRenamed` — optional `{ chatId, title }` for open-thread UI.
- `apexChatDeleted` — `{ chatId }`; parent calls `onNewChat` when `activeChatId` matches.

## Production rollout

No new env vars. Oracle/production uses the same Redis PATCH/DELETE endpoints. Remove only local episodic/SQLite dummy config before prod; sidebar code is shared.

## Files touched

- Backend: `models.py` (`PatchConversationBody`), `redis_store.py`, `conversations.py`
- Frontend: `Sidebar.tsx`, `chat-storage.ts`, `imported-chat-storage.ts`, `app/api/conversations/[id]/route.ts`
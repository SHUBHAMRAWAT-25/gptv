"""MemoryManager: forgetting a conversation the user deleted.

Deleting a chat used to remove only the sidebar copy; its summary and messages
stayed in memory and could be used in later answers.

The conversation id is first added to a per-user Redis set of deleted chats.
Reads skip those ids and no new memory is written for them, so a deleted chat
stays out even while a store is down, or when a turn or summary was still being
written at that moment. Then every copy is removed: Redis, Qdrant and Oracle
(queued for retry while Oracle cannot be reached).

Facts about the user in the profile (EM_USER_SUMMARY) belong to the user, not
to one chat, and are kept.
"""

import logging
from typing import Any, Dict, Set

from app.features.memory.stores.oracle_retry_queue import is_oracle_unreachable

logger = logging.getLogger("app.features.memory.service.manager")


class DeletionMixin:
    """Deletion methods of MemoryManager."""

    async def deleted_conversation_ids(self, login_id: str) -> Set[str]:
        """Conversations login_id deleted. Raises when Redis cannot be read."""
        return await self.raw_turn_store.deleted_conversations(login_id)

    async def _is_deleted_conversation(self, login_id: str, conversation_id: str) -> bool:
        """False when it cannot be checked: normal chats must keep working."""
        try:
            return conversation_id in await self.deleted_conversation_ids(login_id)
        except Exception:
            return False

    async def forget_conversation(self, login_id: str, conversation_id: str) -> None:
        """Remove every memory copy of one of login_id's conversations. Never raises."""
        if not login_id or not conversation_id:
            return
        steps = (
            ("mark", lambda: self.raw_turn_store.forget(login_id, conversation_id)),
            ("summary cache", lambda: self.conversation_summary_store.forget(login_id, conversation_id)),
            ("vectors", lambda: self._forget_vectors(login_id, conversation_id)),
            ("oracle", lambda: self._forget_in_oracle(login_id, conversation_id)),
        )
        for name, step in steps:
            try:
                await step()
            except Exception as exc:
                logger.warning("[MEMORY_DELETE] %s step failed for conversation=%s: %s",
                               name, conversation_id, type(exc).__name__)

    async def _forget_vectors(self, login_id: str, conversation_id: str) -> None:
        if self.qdrant_client:
            await self.qdrant_client.delete_by_conversation(
                conversation_id=conversation_id, login_id=login_id)

    async def _forget_in_oracle(self, login_id: str, conversation_id: str) -> None:
        if not getattr(self.oracle_dal, "configured", False):
            return
        try:
            await self.oracle_dal.forget_conversation(login_id, conversation_id)
        except Exception as exc:
            if not is_oracle_unreachable(exc):
                raise
            await self.oracle_retry_queue.add(
                "forget_conversation", {"login_id": login_id, "conversation_id": conversation_id})

    async def _retry_forget_conversation(self, payload: Dict[str, Any]) -> bool:
        await self.oracle_dal.forget_conversation(payload["login_id"], payload["conversation_id"])
        return True

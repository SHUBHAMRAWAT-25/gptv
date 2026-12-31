"""MemoryManager: taking in a chat turn and storing it (Qdrant, Oracle, raw turns, user summary).

Moved out of manager.py unchanged. MemoryManager inherits this class.
"""

import logging
import asyncio
import time
from typing import Any, Dict, List, Optional
from uuid import uuid4
from app.features.memory.config import profile_smart_update_enabled
from app.features.memory.stores.embeddings_client import EmbeddingsServiceError
from app.features.memory.stores.dal import MemoryEntry, OracleDALError

# Same logger as manager.py, so log lines keep their source name.
logger = logging.getLogger("app.features.memory.service.manager")


class IngestMixin:
    """Ingest methods of MemoryManager."""

    async def ingest_turn(
        self,
        login_id: str,
        conversation_id: str,
        human_message: str,
        ai_message: str,
        model_name: Optional[str] = None,
        background: bool = True,
        has_unanalyzed_attachments: bool = False,
        confidence: Optional[float] = None,
        temporary_chat: bool = False,
        update_profile: bool = True,
        previous_exchange: Optional[Dict[str, str]] = None,
    ) -> Optional[str]:
        """Ingest a completed chat turn into episodic memory.

        previous_exchange is the message and answer before this turn, for the
        profile update (used only with PROFILE_SMART_UPDATE_ENABLED).

        update_profile=False skips the user-profile (summary) update, e.g.
        when the caller could not verify that login_id is the user.

        Stores the turn in Oracle synchronously and queues for
        async vector storage. Uses write-behind pattern for
        eventual consistency.

        Args:
            login_id: User login identifier
            conversation_id: Conversation identifier
            human_message: User's message text
            ai_message: Assistant's response text
            model_name: LLM model used for response
            background: Whether to run asynchronously
            has_unanalyzed_attachments: True when the caller detected files
                were attached to this turn but no content-analysis tool
                actually ran - i.e. the response may describe file content
                that was never really read. When True, the background
                worker skips summarization/persona extraction for this turn
                entirely (raw storage above still happens, for conversation
                replay - only cross-conversation memory derivation is
                skipped) so a possibly-fabricated file analysis is never
                immortalized as "remembered" fact.
            confidence: The agent's own confidence score for this turn, if
                available. Turns below config.memory_min_confidence_to_summarize
                are skipped the same way (0 disables this check).
            temporary_chat: If True, skip all memory storage (Qdrant, Oracle, Redis)

        Returns:
            Message ID if queued, None if disabled
        """
        logger.info(
            "=== EPISODIC MEMORY INGEST_TURN STARTED ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "semantic_search_enabled": self.config.semantic_search_enabled,
                "has_unanalyzed_attachments": has_unanalyzed_attachments,
                "confidence": confidence,
                "human_message_length": len(human_message),
                "ai_message_length": len(ai_message),
                "model_name": model_name,
                "temporary_chat": temporary_chat
            }
        )

        # Skip ingestion if temporary chat mode is enabled
        if temporary_chat:
            logger.info(
                "=== EPISODIC MEMORY INGEST_TURN SKIPPED: TEMPORARY CHAT MODE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return None

        # The user deleted this chat while its answer was being written.
        if await self._is_deleted_conversation(login_id, conversation_id):
            return None

        # One timestamp for the Redis copy and the Oracle rows of this turn,
        # so the past-conversation search sees the same turn in both.
        turn_ts = int(time.time() * 1000)
        if getattr(self.config, "raw_turn_search_enabled", False):
            if not await self.raw_turn_store.append(
                login_id, conversation_id, turn_ts, human_message, ai_message
            ):
                logger.warning(
                    "[RAW_TURNS] Redis copy of a turn not stored (conversation=%s); "
                    "the search falls back to Oracle", conversation_id,
                )

        if not self.config.semantic_search_enabled:
            if self.config.summary_enabled and update_profile:
                # In the background: the model call must not hold up the
                # chat request that is waiting for ingest_turn to return.
                self._spawn_background(self._update_user_summary(
                    login_id=login_id,
                    human_message=human_message,
                    ai_message=ai_message,
                    has_unanalyzed_attachments=has_unanalyzed_attachments,
                    confidence=confidence,
                    **({"previous_exchange": previous_exchange} if previous_exchange else {}),
                ))
            logger.warning(
                "=== EPISODIC MEMORY VECTOR INGEST SKIPPED (semantic search disabled) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return None

        # Store in Qdrant synchronously (primary storage)
        try:
            logger.info(
                "=== EPISODIC MEMORY STORING IN QDRANT (PRIMARY) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "human_message_length": len(human_message),
                    "ai_message_length": len(ai_message),
                    "model_name": model_name
                }
            )
            await self._store_in_qdrant(
                login_id=login_id,
                conversation_id=conversation_id,
                human_message=human_message,
                ai_message=ai_message,
                model_name=model_name,
                temporary_chat=temporary_chat,
            )
            logger.info(
                "=== EPISODIC MEMORY QDRANT STORAGE SUCCESSFUL ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
        except Exception as exc:
            logger.error(
                "=== EPISODIC MEMORY QDRANT STORAGE FAILED ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "error": str(exc),
                    "exception_type": type(exc).__name__
                },
                exc_info=True
            )

        # Store in Oracle asynchronously (secondary storage)
        try:
            logger.info(
                "=== EPISODIC MEMORY STORING IN ORACLE (SECONDARY) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "human_message_length": len(human_message),
                    "ai_message_length": len(ai_message),
                    "model_name": model_name
                }
            )
            await self._store_in_oracle(
                login_id=login_id,
                conversation_id=conversation_id,
                human_message=human_message,
                ai_message=ai_message,
                model_name=model_name,
                temporary_chat=temporary_chat,
                turn_ts=turn_ts,
            )
            logger.info(
                "=== EPISODIC MEMORY ORACLE STORAGE SUCCESSFUL ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
        except Exception as exc:
            logger.warning(
                "=== EPISODIC MEMORY ORACLE STORAGE FAILED (NON-CRITICAL) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "error": str(exc),
                    "exception_type": type(exc).__name__
                }
            )

        # Queue for async vector storage
        ingest_item = {
            "login_id": login_id,
            "conversation_id": conversation_id,
            "human_message": human_message,
            "ai_message": ai_message,
            "model_name": model_name,
            "has_unanalyzed_attachments": has_unanalyzed_attachments,
            "confidence": confidence,
            "temporary_chat": temporary_chat,
            "update_profile": update_profile,
        }
        if previous_exchange:
            ingest_item["previous_exchange"] = previous_exchange

        try:
            logger.info(
                "=== EPISODIC MEMORY ADDING TO INGEST QUEUE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "queue_size_before": self._ingest_queue.qsize(),
                    "ingest_item_keys": list(ingest_item.keys())
                }
            )
            self._ingest_queue.put_nowait(ingest_item)
            logger.info(
                "=== EPISODIC MEMORY QUEUE ADDITION SUCCESSFUL ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "queue_size_after": self._ingest_queue.qsize()
                }
            )
            return ingest_item.get("message_id")
        except asyncio.QueueFull:
            logger.error(
                "=== EPISODIC MEMORY QUEUE FULL - DROPPING MEMORY ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "queue_size": self._ingest_queue.qsize(),
                    "current_queue_items": self._ingest_queue.qsize()
                }
            )
            return None
    
    async def _store_in_qdrant(
        self,
        login_id: str,
        conversation_id: str,
        human_message: str,
        ai_message: str,
        model_name: Optional[str] = None,
        temporary_chat: bool = False,
    ) -> None:
        """Store turn content in Qdrant (primary storage).

        Generates embeddings and stores both human and AI messages
        in Qdrant with synchronous operations.
        """
        # Skip storage if temporary chat mode is enabled
        if temporary_chat:
            logger.info(
                "=== EPISODIC MEMORY QDRANT STORAGE SKIPPED: TEMPORARY CHAT MODE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return

        if not self.qdrant_client or not self.embeddings_client:
            logger.warning(
                "Qdrant or embeddings client not available - skipping Qdrant storage. "
                "login_id=%s, conversation_id=%s",
                login_id,
                conversation_id
            )
            return

        if not self.qdrant_client.is_available:
            logger.warning(
                "Qdrant unavailable - skipping Qdrant storage. "
                "login_id=%s, conversation_id=%s",
                login_id,
                conversation_id
            )
            return

        logger.debug(
            "_store_in_qdrant called - login_id=%s, conversation_id=%s, "
            "human_len=%d, ai_len=%d, model_name=%s",
            login_id,
            conversation_id,
            len(human_message),
            len(ai_message),
            model_name
        )

        human_id = str(uuid4())
        ai_id = str(uuid4())
        turn_ts = int(time.time() * 1000)

        logger.debug(
            "Created message IDs - human_id=%s, ai_id=%s",
            human_id,
            ai_id
        )

        # Generate embeddings for both messages
        try:
            human_vector = await self.embeddings_client.generate_embedding(human_message)
            ai_vector = await self.embeddings_client.generate_embedding(ai_message)

            logger.debug(
                "Generated embeddings - human_vector_len=%d, ai_vector_len=%d",
                len(human_vector),
                len(ai_vector)
            )

            # Store human message
            await self.qdrant_client.upsert_memory(
                message_id=human_id,
                conversation_id=conversation_id,
                login_id=login_id,
                role="user",
                content=human_message,
                vector=human_vector,
                timestamp_ms=turn_ts,
                memory_type="turn",
            )

            # Store AI message
            await self.qdrant_client.upsert_memory(
                message_id=ai_id,
                conversation_id=conversation_id,
                login_id=login_id,
                role="assistant",
                content=ai_message,
                vector=ai_vector,
                timestamp_ms=turn_ts,
                memory_type="turn",
            )

            logger.debug(
                "Successfully stored both messages in Qdrant - human_id=%s, ai_id=%s",
                human_id,
                ai_id
            )

        except Exception as exc:
            logger.error(
                "Failed to store messages in Qdrant: %s. "
                "login_id=%s, conversation_id=%s",
                exc,
                login_id,
                conversation_id,
                exc_info=True
            )
            raise

    async def _store_in_oracle(
        self,
        login_id: str,
        conversation_id: str,
        human_message: str,
        ai_message: str,
        model_name: Optional[str] = None,
        temporary_chat: bool = False,
        turn_ts: Optional[int] = None,
    ) -> None:
        """Store turn content in Oracle (secondary storage).

        Failures here are logged but don't affect the primary workflow. A
        write that fails because Oracle could not be reached (down, or not
        reached at startup) is queued in Redis and written once it is back
        (oracle_retry_queue.py), with the same message ids and timestamp.
        A write Oracle rejected for its data is logged and not retried.
        """
        # Skip storage if temporary chat mode is enabled
        if temporary_chat:
            logger.info(
                "=== EPISODIC MEMORY ORACLE STORAGE SKIPPED: TEMPORARY CHAT MODE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return

        payload = {
            "login_id": login_id,
            "conversation_id": conversation_id,
            "human_message": human_message,
            "ai_message": ai_message,
            "model_name": model_name,
            "turn_ts": int(turn_ts or time.time() * 1000),
            "human_id": str(uuid4()),
            "ai_id": str(uuid4()),
        }
        try:
            await self._write_turn_to_oracle(**payload)
        except Exception as exc:
            await self._queue_if_unreachable(
                "turn", payload, exc, f"turn (conversation={conversation_id})"
            )

    async def _write_turn_to_oracle(
        self,
        login_id: str,
        conversation_id: str,
        human_message: str,
        ai_message: str,
        model_name: Optional[str],
        turn_ts: int,
        human_id: str,
        ai_id: str,
    ) -> None:
        """Write one turn's two messages and the conversation's activity time.

        Raises on any failure. Safe to repeat: the message ids are fixed, so
        messages an earlier attempt already committed (unique key ORA-00001)
        count as written, and the activity time never moves back.
        """
        if not self.oracle_dal._connected:
            raise OracleDALError("Oracle connection not available")

        # Use default embedding dimension (1024 based on logs showing vector_len=1024)
        default_embedding_dim = 1024

        human_memory = MemoryEntry(
            message_id=human_id,
            conversation_id=conversation_id,
            login_id=login_id,
            role="user",
            content=human_message,
            model_name=model_name,
            sequence_no=0,
            embedding_dim=default_embedding_dim,
            timestamp_ms=turn_ts,
        )
        ai_memory = MemoryEntry(
            message_id=ai_id,
            conversation_id=conversation_id,
            login_id=login_id,
            role="assistant",
            content=ai_message,
            model_name=model_name,
            sequence_no=1,
            embedding_dim=default_embedding_dim,
            timestamp_ms=turn_ts,
        )

        try:
            stored = await self.oracle_dal.store_batch_memories([human_memory, ai_memory])
        except OracleDALError as exc:
            if "ORA-00001" not in str(exc):
                raise
            logger.info(
                "Turn %s/%s already in Oracle (earlier attempt committed)", human_id, ai_id
            )
            stored = 2
        if stored != 2:
            raise OracleDALError(f"stored {stored} of 2 messages")

        # Record activity for the idle-consolidation sweep.
        await self.oracle_dal.touch_conversation(conversation_id, login_id, turn_ts, strict=True)

    async def _ingest_worker(self) -> None:
        """Background worker for async vector ingestion.

        Processes queued ingest items, generates embeddings,
        and stores vectors in Qdrant.
        """
        logger.info("=== EPISODIC MEMORY INGEST WORKER STARTED ===")
        while not self._shutting_down:
            try:
                # Wait for item with timeout
                try:
                    item = await asyncio.wait_for(
                        self._ingest_queue.get(),
                        timeout=1.0,
                    )
                    logger.info(
                        "=== EPISODIC MEMORY INGEST WORKER GOT ITEM ===",
                        extra={
                            "login_id": item.get("login_id"),
                            "conversation_id": item.get("conversation_id"),
                            "queue_size": self._ingest_queue.qsize(),
                            "item_keys": list(item.keys())
                        }
                    )
                except asyncio.TimeoutError:
                    continue

                await self._process_ingest(item)
                self._ingest_queue.task_done()
                logger.info(
                    "=== EPISODIC MEMORY INGEST WORKER COMPLETED PROCESSING ===",
                    extra={
                        "queue_size": self._ingest_queue.qsize()
                    }
                )

            except asyncio.CancelledError:
                logger.info("=== EPISODIC MEMORY INGEST WORKER CANCELLED ===")
                break
            except Exception as exc:
                logger.error(
                    "=== EPISODIC MEMORY INGEST WORKER ERROR ===",
                    extra={
                        "error": str(exc),
                        "exception_type": type(exc).__name__
                    },
                    exc_info=True
                )
                await asyncio.sleep(5)

    async def _store_raw_turn_embeddings(
        self,
        login_id: str,
        conversation_id: str,
        human_message: str,
        ai_message: str,
        temporary_chat: bool = False,
    ) -> None:
        """Embed and store raw human+assistant turns (pre-summarization behavior).

        Used whenever summarization is disabled or extraction fails, so
        ingestion never regresses versus the original behavior.
        """
        # Skip storage if temporary chat mode is enabled
        if temporary_chat:
            logger.info(
                "=== EPISODIC MEMORY RAW TURN STORAGE SKIPPED: TEMPORARY CHAT MODE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return

        message_id = str(uuid4())

        texts_to_embed = []
        if human_message.strip():
            texts_to_embed.append(("user", human_message))
        if ai_message.strip():
            texts_to_embed.append(("assistant", ai_message))

        if not texts_to_embed:
            return

        for role, text in texts_to_embed:
            try:
                vector = await self.embeddings_client.generate_embedding(text)

                if self.qdrant_client:
                    await self.qdrant_client.upsert_memory(
                        message_id=message_id,
                        conversation_id=conversation_id,
                        login_id=login_id,
                        role=role,
                        content=text,
                        vector=vector,
                        timestamp_ms=int(time.time() * 1000),
                        memory_type="turn",
                    )

                logger.info(
                    "Ingested raw %s turn for conversation %s - message_id=%s",
                    role, conversation_id, message_id,
                )
            except EmbeddingsServiceError as exc:
                logger.error(
                    "Failed to generate embedding for %s message: %s. "
                    "login_id=%s, conversation_id=%s",
                    role, exc, login_id, conversation_id,
                )
            except Exception as exc:
                logger.error(
                    "Error ingesting %s memory: %s. login_id=%s, conversation_id=%s",
                    role, exc, login_id, conversation_id, exc_info=True,
                )

    async def _update_user_summary(
        self,
        login_id: str,
        human_message: str,
        ai_message: str,
        has_unanalyzed_attachments: bool = False,
        confidence: Optional[float] = None,
        previous_exchange: Optional[Dict[str, str]] = None,
        extracted_facts: Optional[List[Dict[str, Any]]] = None,
    ) -> bool:
        """Extract, cache, and persist durable user facts for one turn."""
        if not self.config.summary_enabled:
            return False
        if self._is_trivial_turn(human_message) and not self._confirms_a_question(
            human_message, previous_exchange
        ):
            return False
        if (
            has_unanalyzed_attachments
            and self.config.memory_gate_unanalyzed_attachments
        ):
            return False
        if (
            self.config.memory_min_confidence_to_summarize > 0
            and confidence is not None
            and confidence < self.config.memory_min_confidence_to_summarize
        ):
            return False
        from app.features.memory.summaries.user_summary import ProfileOracleUnavailable

        # Only the smart profile update uses these (PROFILE_SMART_UPDATE_ENABLED).
        extra = {
            key: value for key, value in (
                ("previous_exchange", previous_exchange),
                ("extracted_facts", extracted_facts),
            ) if value
        }

        # Hybrid store off: an update that found Oracle unreachable is
        # written once Oracle is back (the hybrid store retries its own).
        try:
            return await self.user_summary_service.update_from_turn(
                login_id=login_id,
                human_message=human_message,
                ai_message=ai_message,
                raise_on_oracle_failure=self._profile_retry_enabled,
                **extra,
            )
        except ProfileOracleUnavailable as exc:
            await self._queue_profile_retry(
                login_id, exc, "profile_turn",
                {"login_id": login_id, "human_message": human_message, "ai_message": ai_message,
                 **extra},
            )
            # Handled: the extracted-fact fallback must not write a second
            # copy while the queued update is pending.
            return True
        except Exception as exc:
            logger.warning(
                "[SESSION_SUMMARY] Failed to update user summary for login=%s: %s",
                login_id,
                exc,
                exc_info=True,
            )
            return False

    @staticmethod
    def _confirms_a_question(
        human_message: str, previous_exchange: Optional[Dict[str, str]]
    ) -> bool:
        """A bare "yes" that answers the assistant's question (smart profile update)."""
        if not previous_exchange or not profile_smart_update_enabled():
            return False
        from app.features.memory.profile_update.service import answers_a_question

        return answers_a_question(human_message, previous_exchange)

    async def _smart_profile_update(
        self, item: Dict[str, Any], profile_facts: Optional[List[Dict[str, Any]]] = None
    ) -> None:
        """PROFILE_SMART_UPDATE_ENABLED: one update from the model's and the extracted facts."""
        if not item.get("update_profile", True):
            return
        await self._update_user_summary(
            login_id=item["login_id"],
            human_message=item["human_message"],
            ai_message=item["ai_message"],
            has_unanalyzed_attachments=bool(item.get("has_unanalyzed_attachments")),
            confidence=item.get("confidence"),
            previous_exchange=item.get("previous_exchange"),
            extracted_facts=profile_facts,
        )

    async def _process_ingest(
        self,
        item: Dict[str, Any]
    ) -> None:
        """Process a single ingest item.

        Tries extraction (persona facts + one episodic summary) via a single
        background LLM call - this runs in the async ingest worker, fully
        decoupled from the user-facing chat response, so it adds no latency
        to the request path. Falls back to embedding the raw turn (original
        behavior) when summarization is disabled, the turn is trivial
        (greeting/ack), or extraction fails for any reason.
        """
        login_id = item["login_id"]
        conversation_id = item["conversation_id"]
        human_message = item["human_message"]
        ai_message = item["ai_message"]
        temporary_chat = item.get("temporary_chat", False)

        # Skip processing if temporary chat mode is enabled
        if temporary_chat:
            logger.info(
                "=== EPISODIC MEMORY INGEST PROCESS SKIPPED: TEMPORARY CHAT MODE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            return

        logger.info(
            "=== EPISODIC MEMORY INGEST PROCESS START ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "human_message_length": len(human_message),
                "ai_message_length": len(ai_message),
                "has_unanalyzed_attachments": item.get("has_unanalyzed_attachments"),
                "confidence": item.get("confidence"),
                "semantic_search_enabled": self.config.semantic_search_enabled,
                "summarization_enabled": self.config.memory_summarization_enabled
            }
        )

        # CHECK 1: Trivial turn detection
        is_trivial = self._is_trivial_turn(human_message)
        logger.info(
            "=== EPISODIC MEMORY CHECK 1: TRIVIAL TURN DETECTION ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "is_trivial": is_trivial,
                "human_message_preview": (human_message or "")[:100]
            }
        )
        smart_profile = profile_smart_update_enabled()
        if is_trivial:
            if smart_profile and self._confirms_a_question(
                human_message, item.get("previous_exchange")
            ):
                await self._smart_profile_update(item)
            logger.info(
                "=== EPISODIC MEMORY INGEST SKIPPED (trivial turn) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "human_message_preview": (human_message or "")[:100]
                }
            )
            return

        # CHECK 2: Unanalyzed attachments guard
        has_unanalyzed = item.get("has_unanalyzed_attachments")
        gate_enabled = self.config.memory_gate_unanalyzed_attachments
        logger.info(
            "=== EPISODIC MEMORY CHECK 2: UNANALYZED ATTACHMENTS GUARD ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "has_unanalyzed_attachments": has_unanalyzed,
                "gate_enabled": gate_enabled,
                "would_skip": bool(has_unanalyzed and gate_enabled)
            }
        )
        if has_unanalyzed and gate_enabled:
            logger.info(
                "=== EPISODIC MEMORY INGEST SKIPPED (unanalyzed attachments) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "human_message_preview": (human_message or "")[:100]
                }
            )
            return

        # CHECK 3: Confidence threshold
        min_confidence = self.config.memory_min_confidence_to_summarize
        turn_confidence = item.get("confidence")
        confidence_skip = (
            min_confidence > 0
            and turn_confidence is not None
            and turn_confidence < min_confidence
        )
        logger.info(
            "=== EPISODIC MEMORY CHECK 3: CONFIDENCE THRESHOLD ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id,
                "min_confidence": min_confidence,
                "turn_confidence": turn_confidence,
                "would_skip": confidence_skip
            }
        )
        if confidence_skip:
            logger.info(
                "=== EPISODIC MEMORY INGEST SKIPPED (low confidence) ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id,
                    "confidence": turn_confidence,
                    "threshold": min_confidence
                }
            )
            return

        # User-profile summaries are independent of episodic vector
        # summarization. They are updated after the response and before the
        # next request can retrieve memory.
        # The smart update runs after the extraction below instead, so both
        # models' facts are saved together.
        profile_updated = False
        if item.get("update_profile", True) and not smart_profile:
            profile_updated = await self._update_user_summary(
                login_id=login_id,
                human_message=human_message,
                ai_message=ai_message,
                has_unanalyzed_attachments=bool(has_unanalyzed),
                confidence=turn_confidence,
            )

        # CHECK 4: Summarization enabled + extraction
        extraction = None
        if self.config.memory_summarization_enabled:
            logger.info(
                "=== EPISODIC MEMORY CHECK 4: ATTEMPTING LLM EXTRACTION ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            extraction = await self._extract_memory(human_message, ai_message)
            if extraction:
                profile_facts = extraction.get("profile_facts", [])
                episodic_summary = extraction.get("episodic_summary")
                topic = extraction.get("topic")
                logger.info(
                    "=== EPISODIC MEMORY LLM EXTRACTION SUCCESSFUL ===",
                    extra={
                        "login_id": login_id,
                        "conversation_id": conversation_id,
                        "profile_facts_count": len(profile_facts),
                        "episodic_summary_preview": (episodic_summary or "")[:200] if episodic_summary else "NULL",
                        "topic": topic
                    }
                )
            else:
                logger.warning(
                    "=== EPISODIC MEMORY LLM EXTRACTION FAILED (returned None) ===",
                    extra={
                        "login_id": login_id,
                        "conversation_id": conversation_id
                    }
                )
        else:
            logger.info(
                "=== EPISODIC MEMORY SUMMARIZATION DISABLED - USING RAW TURN STORAGE ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            if smart_profile:
                await self._smart_profile_update(item)
            # When summarization is disabled, skip extraction entirely
            await self._store_raw_turn_embeddings(
                login_id, conversation_id, human_message, ai_message, temporary_chat
            )
            return

        if smart_profile:
            await self._smart_profile_update(item, (extraction or {}).get("profile_facts"))

        # FINAL DECISION: Store extraction or fall back to raw
        if extraction is not None:
            logger.info(
                "=== EPISODIC MEMORY STORING EXTRACTION ===",
                extra={
                    "login_id": login_id,
                    "conversation_id": conversation_id
                }
            )
            if (
                not profile_updated
                and not smart_profile
                and self.config.summary_enabled
                and item.get("update_profile", True)
            ):
                from app.features.memory.summaries.user_summary import (
                    ProfileOracleUnavailable,
                )

                facts = extraction.get("profile_facts") or []
                try:
                    await self.user_summary_service.update_from_profile_facts(
                        login_id=login_id,
                        profile_facts=facts,
                        raise_on_oracle_failure=self._profile_retry_enabled,
                    )
                except ProfileOracleUnavailable as exc:
                    await self._queue_profile_retry(
                        login_id, exc, "profile_facts",
                        {"login_id": login_id, "profile_facts": facts},
                    )
                except Exception:
                    logger.warning(
                        "[SESSION_SUMMARY] Extracted fact fallback failed for login=%s",
                        login_id, exc_info=True,
                    )
            await self._store_extraction(login_id, conversation_id, extraction)
            return

        logger.info(
            "=== EPISODIC MEMORY FALLING BACK TO RAW TURN STORAGE ===",
            extra={
                "login_id": login_id,
                "conversation_id": conversation_id
            }
        )
        await self._store_raw_turn_embeddings(
            login_id, conversation_id, human_message, ai_message, temporary_chat
        )

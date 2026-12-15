"""API routes for episodic memory management.

Provides endpoints for health checks, manual memory queries,
ingestion, and cache invalidation.
"""

import logging
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from apex_backend.episodic_memory.memory_manager import MemoryManager

logger = logging.getLogger(__name__)


# ── Request/Response Models ────────────────────────────────────────────────────


class HealthResponse(BaseModel):
    """Health check response."""

    service: str
    enabled: bool
    started: bool
    status: str
    components: Dict[str, Any]


class MemoryQueryRequest(BaseModel):
    """Memory query request."""

    login_id: str = Field(..., description="User login identifier")
    query_text: str = Field(..., description="Query text for semantic search")
    exclude_conversation_id: Optional[str] = Field(
        None, description="Exclude current conversation"
    )
    top_k: Optional[int] = Field(None, description="Number of results")


class MemoryQueryResponse(BaseModel):
    """Memory query response."""

    success: bool
    memories: List[Dict[str, Any]]
    count: int


class MemoryIngestRequest(BaseModel):
    """Memory ingestion request."""

    login_id: str = Field(..., description="User login identifier")
    conversation_id: str = Field(..., description="Conversation identifier")
    human_message: str = Field(..., description="User message")
    ai_message: str = Field(..., description="Assistant response")
    model_name: Optional[str] = Field(None, description="LLM model name")


class MemoryIngestResponse(BaseModel):
    """Memory ingestion response."""

    success: bool
    message_id: Optional[str] = None
    message: str = ""


class MemoryDeleteRequest(BaseModel):
    """Memory deletion request."""

    login_id: str = Field(..., description="User login identifier")
    conversation_id: Optional[str] = Field(
        None, description="Conversation to delete (if None, delete all for user)"
    )


class MemoryDeleteResponse(BaseModel):
    """Memory deletion response."""

    success: bool
    deleted_count: int
    message: str


class SemanticSearchRequest(BaseModel):
    """Semantic search request."""

    login_id: str = Field(..., description="User login identifier")
    query_text: str = Field(..., description="Query text")
    exclude_conversation_id: Optional[str] = Field(
        default=None, description="Exclude current conversation"
    )
    top_k: int = Field(5, ge=1, le=20)
    similarity_threshold: float = Field(
        0.7, ge=0.0, le=1.0, description="Minimum similarity score"
    )


class SemanticSearchResponse(BaseModel):
    """Semantic search response."""

    success: bool
    results: List[Dict[str, Any]]
    count: int


# ── Router ─────────────────────────────────────────────────────────────────────


def build_router(memory_manager: MemoryManager) -> APIRouter:
    """Build the memory API router.
    
    Args:
        memory_manager: Initialized MemoryManager instance
        
    Returns:
        Configured APIRouter
    """
    router = APIRouter(prefix="/memory", tags=["episodic-memory"])
    
    @router.get(
        "/health",
        response_model=HealthResponse,
        summary="Memory service health check",
    )
    async def get_health() -> HealthResponse:
        """Get comprehensive health status of memory services."""
        health = await memory_manager.health_check()
        return HealthResponse(**health)
    
    @router.post(
        "/query",
        response_model=MemoryQueryResponse,
        summary="Query episodic memory",
    )
    async def query_memory(request: MemoryQueryRequest) -> MemoryQueryResponse:
        """Retrieve semantically relevant memories."""
        try:
            memories = await memory_manager.retrieve_relevant_memories(
                login_id=request.login_id,
                query_text=request.query_text,
                exclude_conversation_id=request.exclude_conversation_id,
                top_k=request.top_k,
            )
            return MemoryQueryResponse(
                success=True,
                memories=memories,
                count=len(memories),
            )
        except Exception as exc:
            logger.error("Memory query failed: %s", exc)
            raise HTTPException(
                status_code=500,
                detail=f"Memory query failed: {str(exc)}",
            )
    
    @router.post(
        "/ingest",
        response_model=MemoryIngestResponse,
        summary="Ingest chat turn into memory",
    )
    async def ingest_memory(request: MemoryIngestRequest) -> MemoryIngestResponse:
        """Manually ingest a chat turn into episodic memory."""
        try:
            message_id = await memory_manager.ingest_turn(
                login_id=request.login_id,
                conversation_id=request.conversation_id,
                human_message=request.human_message,
                ai_message=request.ai_message,
                model_name=request.model_name,
                background=False,
            )
            return MemoryIngestResponse(
                success=True,
                message_id=message_id,
                message="Memory ingested successfully",
            )
        except Exception as exc:
            logger.error("Memory ingestion failed: %s", exc)
            raise HTTPException(
                status_code=500,
                detail=f"Memory ingestion failed: {str(exc)}",
            )
    
    @router.post(
        "/semantic-search",
        response_model=SemanticSearchResponse,
        summary="Semantic search with custom parameters",
    )
    async def semantic_search(
        request: SemanticSearchRequest,
    ) -> SemanticSearchResponse:
        """Perform semantic search with custom parameters."""
        try:
            memories = await memory_manager.retrieve_relevant_memories(
                login_id=request.login_id,
                query_text=request.query_text,
                exclude_conversation_id=request.exclude_conversation_id,
                top_k=request.top_k,
            )
            
            # Filter by similarity threshold
            filtered = [
                m for m in memories
                if m.get("similarity_score", 0.0) >= request.similarity_threshold
            ]
            
            return SemanticSearchResponse(
                success=True,
                results=filtered,
                count=len(filtered),
            )
        except Exception as exc:
            logger.error("Semantic search failed: %s", exc)
            raise HTTPException(
                status_code=500,
                detail=f"Semantic search failed: {str(exc)}",
            )
    
    @router.post(
        "/invalidate",
        response_model=MemoryDeleteResponse,
        summary="Invalidate memory cache",
    )
    async def invalidate_cache(
        request: MemoryDeleteRequest,
    ) -> MemoryDeleteResponse:
        """Invalidate/delete memory entries."""
        try:
            deleted = 0
            if request.conversation_id:
                deleted = await memory_manager.oracle_dal.delete_by_conversation(
                    conversation_id=request.conversation_id,
                    login_id=request.login_id,
                )
                if memory_manager.qdrant_client:
                    await memory_manager.qdrant_client.delete_by_conversation(
                        conversation_id=request.conversation_id,
                        login_id=request.login_id,
                    )
            else:
                # Delete all memories for user (both Oracle and Qdrant)
                memories = await memory_manager.oracle_dal.get_memories_by_login(
                    login_id=request.login_id,
                )
                for memory in memories:
                    deleted += await memory_manager.oracle_dal.delete_by_hash(
                        content_hash=memory.content_hash or "",
                        login_id=request.login_id,
                    )
            
            return MemoryDeleteResponse(
                success=True,
                deleted_count=deleted,
                message=f"Deleted {deleted} memory entries",
            )
        except Exception as exc:
            logger.error("Cache invalidation failed: %s", exc)
            raise HTTPException(
                status_code=500,
                detail=f"Cache invalidation failed: {str(exc)}",
            )
    
    @router.get(
        "/conversation/{conversation_id}",
        response_model=MemoryQueryResponse,
        summary="Get memories for a conversation",
    )
    async def get_conversation_memories(
        conversation_id: str,
        login_id: str = Query(..., description="User login identifier"),
        limit: int = Query(50, ge=1, le=100, description="Maximum memories"),
    ) -> MemoryQueryResponse:
        """Get all memories for a specific conversation."""
        try:
            memories = await memory_manager.oracle_dal.get_memories_by_conversation(
                conversation_id=conversation_id,
                login_id=login_id,
                limit=limit,
            )
            
            return MemoryQueryResponse(
                success=True,
                memories=[m.to_dict() for m in memories],
                count=len(memories),
            )
        except Exception as exc:
            logger.error("Failed to get conversation memories: %s", exc)
            raise HTTPException(
                status_code=500,
                detail=f"Failed to retrieve conversation memories: {str(exc)}",
            )
    
    return router
"""Episodic Memory package for APEX backend.

Provides semantic recall capabilities using Qdrant vector database
and an embeddings service for conversation memory management.
"""

from app.features.memory.config import EpisodicMemoryConfig
from app.features.memory.service.manager import MemoryManager

__all__ = [
    "EpisodicMemoryConfig",
    "MemoryManager",
]
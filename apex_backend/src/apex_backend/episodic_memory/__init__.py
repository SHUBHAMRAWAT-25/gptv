"""Episodic Memory package for APEX backend.

Provides semantic recall capabilities using Qdrant vector database
and an embeddings service for conversation memory management.
"""

from apex_backend.episodic_memory.config import EpisodicMemoryConfig
from apex_backend.episodic_memory.memory_manager import MemoryManager

__all__ = [
    "EpisodicMemoryConfig",
    "MemoryManager",
]
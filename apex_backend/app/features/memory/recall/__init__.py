"""Finding the right earlier chat even when failed attempts to recall it are stored.

Off unless PAST_CONTEXT_RELIABLE_RECALL_ENABLED=true; then it extends
search/conversation_consent.py (same consent rules). See service.py.
The switch is reliable_recall_enabled() in memory/config.py.
"""

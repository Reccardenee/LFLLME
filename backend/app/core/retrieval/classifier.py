"""
Query-type classifier — heuristic v1 (Phase D, P1).

Deterministic, transparent: returns {type, confidence, signals} not just string.
If confidence <0.6 → use safe general blend.
Later LLM classifier can replace behind same interface.
"""

import re


def classify(query: str) -> dict:
    """
    Returns {"type": str, "confidence": float, "signals": list[str]}
    Types: narrative, continuity, causal, entity, temporal, research, episodic
    """
    q = query.lower().strip()
    signals: list[str] = []
    # Entity: "what does Maria look like", "describe X"
    if any(p in q for p in ["what does", "describe", "who is", "look like", "appearance"]):
        # check for capitalized entity-like
        ent_signals = [s for s in ["what does", "describe", "who is", "look like"] if s in q]
        return {"type": "entity", "confidence": 0.75, "signals": ent_signals}

    # Temporal: "when did Maria leave", "when", "chapter", "timeline"
    if any(w in q for w in ["when did", "when was", "timeline", "chapter", "when "]):
        sig = [w for w in ["when", "chapter", "timeline", "when did"] if w in q]
        return {"type": "temporal", "confidence": 0.86, "signals": sig}

    # Causal: "why did Marco distrust", "why did", "because", "reason"
    if any(p in q for p in ["why did", "why does", "why is", "because", "reason", "cause"]):
        sig = [p for p in ["why", "because", "reason", "cause"] if p in q]
        return {"type": "causal", "confidence": 0.82, "signals": sig}

    # Research: "find papers", "research", "search", "papers", "arxiv", "evidence"
    if any(w in q for w in ["research", "find papers", "arxiv", "papers", "evidence", "search for"]):
        sig = [w for w in ["research", "papers", "arxiv", "evidence"] if w in q]
        return {"type": "research", "confidence": 0.80, "signals": sig}

    # Episodic: "what happened in chapter", "summarize chapter", "episode"
    if any(p in q for p in ["what happened", "summarize", "recap", "episode", "scene"]):
        sig = [p for p in ["what happened", "summarize", "recap"] if p in q]
        return {"type": "episodic", "confidence": 0.78, "signals": sig}

    # Continuity: "who killed", "is the killer", "contradict", "consistent", "canon"
    if any(p in q for p in ["who killed", "killer", "murderer", "contradict", "canon", "consistent"]):
        sig = [p for p in ["killer", "canon", "contradict"] if p in q]
        return {"type": "continuity", "confidence": 0.80, "signals": sig}

    # Narrative default: "write next scene", "write scene", "continue", "generate"
    if any(p in q for p in ["write", "scene", "chapter", "continue", "generate", "confronts"]):
        sig = [p for p in ["write", "scene"] if p in q]
        return {"type": "narrative", "confidence": 0.88, "signals": sig or ["narrative default"]}

    # Low confidence fallback
    return {"type": "narrative", "confidence": 0.55, "signals": ["general fallback"]}

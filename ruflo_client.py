"""
ruflo_client.py
───────────────
Communicates with Ruflo via subprocess (npx ruflo mcp exec).
This works with Ruflo's stdio transport, which is the supported mode.
"""

import json
import logging
import subprocess
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)

RUFLO_CMD = ["npx", "ruflo", "mcp", "exec"]


def _call(tool: str, params: dict) -> Any:
    """Execute a Ruflo MCP tool via subprocess and return the result."""
    cmd = RUFLO_CMD + ["--tool", tool, "--params", json.dumps(params)]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
        )
        output = result.stdout
        # Extract JSON from the output
        lines = output.strip().split("\n")
        json_lines = []
        in_json = False
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("{") or stripped.startswith("["):
                in_json = True
            if in_json:
                json_lines.append(stripped)
        if json_lines:
            return json.loads("\n".join(json_lines))
        raise RuntimeError(f"No JSON in Ruflo output: {output}")
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Ruflo tool {tool} timed out")
    except FileNotFoundError:
        raise RuntimeError("npx not found — is Node.js installed?")


def is_ruflo_available() -> bool:
    """Return True if Ruflo is reachable."""
    try:
        cmd = ["npx", "ruflo", "mcp", "exec", "--tool", "memory_store",
               "--params", '{"key":"healthcheck","value":"ok","namespace":"system"}']
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        return "[OK] Tool executed" in result.stdout
    except Exception:
        return False


# ── Vector Memory ─────────────────────────────────────────────

def memory_store(key: str, content: str, namespace: str = "study-planner",
                 metadata: Optional[dict] = None) -> dict:
    return _call("memory_store", {
        "key": key,
        "value": content,
        "namespace": namespace,
        "metadata": metadata or {},
    })


def memory_search(query: str, namespace: str = "study-planner",
                  limit: int = 5) -> list[dict]:
    result = _call("memory_search", {
        "query": query,
        "namespace": namespace,
        "limit": limit,
    })
    if isinstance(result, list):
        return result
    return result.get("results", [])


def memory_get(key: str, namespace: str = "study-planner") -> Optional[dict]:
    try:
        return _call("memory_retrieve", {"key": key, "namespace": namespace})
    except Exception:
        return None


def memory_delete(key: str, namespace: str = "study-planner") -> bool:
    try:
        _call("memory_delete", {"key": key, "namespace": namespace})
        return True
    except Exception:
        return False


# ── RAG ───────────────────────────────────────────────────────

RAG_NS = "lecture-rag"


def rag_ingest_chunks(chunks: list[dict], unit_id: int, source_pdf: str) -> int:
    import hashlib
    stored = 0
    for i, chunk in enumerate(chunks):
        key = f"rag:unit{unit_id}:{hashlib.md5(source_pdf.encode()).hexdigest()[:8]}:chunk{i}"
        meta = {
            "unit_id": unit_id,
            "source_pdf": source_pdf,
            "heading": chunk.get("heading", ""),
            "outcome_id": chunk.get("outcome_id"),
            "chunk_index": i,
        }
        memory_store(key, chunk["text"], namespace=RAG_NS, metadata=meta)
        stored += 1
    return stored


def rag_retrieve(query: str, unit_id: int, limit: int = 4) -> list[dict]:
    raw = memory_search(query, namespace=RAG_NS, limit=limit * 3)
    filtered = [
        r for r in raw
        if r.get("metadata", {}).get("unit_id") == unit_id
    ][:limit]
    return [
        {
            "text": r.get("value") or r.get("content", ""),
            "heading": r.get("metadata", {}).get("heading", ""),
            "source_pdf": r.get("metadata", {}).get("source_pdf", ""),
            "score": r.get("score", 0),
        }
        for r in filtered
    ]


# ── Cost tracking (lightweight local log) ─────────────────────

_cost_log: list[dict] = []


def cost_record(workflow: str, model: str, input_tokens: int,
                output_tokens: int) -> None:
    _cost_log.append({
        "workflow": workflow,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "timestamp": int(time.time()),
    })


def cost_summary(workflow: Optional[str] = None) -> dict:
    entries = _cost_log if not workflow else [
        e for e in _cost_log if e["workflow"] == workflow
    ]
    total = sum(e["input_tokens"] + e["output_tokens"] for e in entries)
    by_workflow: dict = {}
    for e in entries:
        w = e["workflow"]
        by_workflow.setdefault(w, 0)
        by_workflow[w] += e["input_tokens"] + e["output_tokens"]
    return {"total_tokens": total, "workflows": by_workflow}
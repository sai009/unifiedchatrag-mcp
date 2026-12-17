"""MCP server exposing UnifiedChatRAG retrieval to Hermes Agent.

Imports UnifiedChatRAG's ask/federated-search/ingest modules in-process (no
HTTP hop) and registers them as stdio MCP tools so Hermes can call them
natively from any conversation.

Run standalone:
    export UCR_ROOT="/path/to/your/unifiedchatrag"   # optional
    python -m venv venv && source venv/bin/activate
    pip install mcp
    python server.py

All paths are resolved from the UCR_ROOT environment variable (default:
$HOME/virtualenvs/unifiedchatrag) so no machine-specific paths or usernames
are baked into the source. Individual export locations can be overridden with
the DEFAULT_* environment variables.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# --- Make UnifiedChatRAG importable ---------------------------------------
# Resolve from environment; never hardcode a home directory or username.
UCR_ROOT = Path(os.environ.get("UCR_ROOT", Path.home() / "virtualenvs" / "unifiedchatrag"))
UCR_VENV_SITE = Path(
    os.environ.get(
        "UCR_VENV_SITE",
        UCR_ROOT
        / "venv"
        / "lib"
        / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "site-packages",
    )
)

for p in (UCR_ROOT, UCR_VENV_SITE):
    sp = str(p)
    if sp not in sys.path:
        sys.path.insert(0, sp)

# Avoid pulling in a different Python's site-packages (Hermes runs 3.11,
# UCR is 3.12). Strip inherited PYTHONPATH like UCR's start.sh does.
sys.path = [p for p in sys.path if "hermes" not in p.lower()]

from mcp.server.fastmcp import FastMCP  # noqa: E402

mcp = FastMCP("unifiedchatrag")

# Lazy imports so the server starts even if Ollama/Qdrant are down.
_ASK_MOD = None
_FED_MOD = None
_INGEST_MOD = None
_DB_MOD = None


def _ask_module():
    global _ASK_MOD
    if _ASK_MOD is None:
        import ask_everything  # noqa: E402
        _ASK_MOD = ask_everything
    return _ASK_MOD


def _fed_module():
    global _FED_MOD
    if _FED_MOD is None:
        import federated_search  # noqa: E402
        _FED_MOD = federated_search
    return _FED_MOD


def _ingest_module():
    global _INGEST_MOD
    if _INGEST_MOD is None:
        import ingest  # noqa: E402
        _INGEST_MOD = ingest
    return _INGEST_MOD


def _db_module():
    global _DB_MOD
    if _DB_MOD is None:
        sys.path.insert(0, str(UCR_ROOT / "storage"))
        import db  # noqa: E402
        _DB_MOD = db
    return _DB_MOD


# Default export locations resolved from UCR_ROOT (each overridable via env).
DEFAULT_CLAUDE = str(
    Path(
        os.environ.get(
            "DEFAULT_CLAUDE",
            UCR_ROOT / "data" / "claude-data-01" / "conversations.json",
        )
    )
)
DEFAULT_CLAUDE_MEMORIES = str(
    Path(
        os.environ.get(
            "DEFAULT_CLAUDE_MEMORIES",
            UCR_ROOT / "data" / "claude-data-01" / "memories.json",
        )
    )
)
DEFAULT_GEMINI = str(
    Path(
        os.environ.get(
            "DEFAULT_GEMINI",
            UCR_ROOT
            / "data"
            / "gemini-data-01"
            / "Gemini in Workspace"
            / "Conversation History",
        )
    )
)
DEFAULT_CHATGPT = str(
    Path(os.environ.get("DEFAULT_CHATGPT", UCR_ROOT / "data" / "openai"))
)
DEFAULT_DB = str(Path(os.environ.get("DEFAULT_DB", UCR_ROOT / "data" / "archive.sqlite3")))


@mcp.tool()
def search(
    query: str,
    systems: str | None = None,
    limit: int = 8,
    per_collection_limit: int = 4,
) -> dict:
    """Semantic search across consolidated chat memories (Claude, Gemini,
    ChatGPT) plus linked local collections (vault, code, podcasts).

    Args:
        query: Natural-language search query.
        systems: Comma-separated systems to search (chat,vault,code,podcasts,
            vault_entities,code_entities,podcast_entities). Defaults to all.
        limit: Max total results returned.
        per_collection_limit: Max results per collection.
    Returns:
        Dict with normalized results and any retrieval errors.
    """
    fed = _fed_module()
    embed_client = fed.EmbeddingClient()  # defaults: ollama localhost:11434, nomic-embed-text
    try:
        query_vector = embed_client.embed(query)
    except fed.EmbeddingError as exc:  # type: ignore[attr-defined]
        return {"ok": False, "error": f"Embedding failed: {exc}"}

    from vector_store import get_client  # noqa: E402

    qdrant = get_client(url="http://localhost:6333")
    sys_keys = [s.strip() for s in systems.split(",")] if systems else None
    try:
        results, errors = fed.federated_search(
            qdrant,
            query_vector=query_vector,
            source_keys=sys_keys,
            final_limit=limit,
            per_collection_limit=per_collection_limit,
        )
    except fed.FederatedSearchError as exc:  # type: ignore[attr-defined]
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"Federated search failed: {exc}"}

    return {"ok": True, "results": results, "errors": errors}


@mcp.tool()
def ask(
    query: str,
    history: str | None = None,
    systems: str | None = None,
    preset: str | None = None,
    limit: int = 8,
    per_collection_limit: int = 4,
    context_chars: int = 12000,
    chat_model: str | None = None,
) -> dict:
    """Cited RAG answer from consolidated Gemini / Claude / ChatGPT memories.

    Retrieves from federated Qdrant collections, builds a cited context
    packet, and asks a local Ollama chat model to answer using only that
    context. Every claim is backed by citation ids pointing back to the
    source conversation/document.

    Args:
        query: The user's question.
        history: Optional JSON string of prior conversation turns
            [{"role": "user"/"assistant", "content": "..."}] for follow-up
            resolution.
        systems: Comma-separated systems to search. Defaults to all.
        preset: Ask preset (fast, balanced, deep). Overrides model/limit.
        limit: Max results retrieved.
        per_collection_limit: Max results per collection.
        context_chars: Max context characters sent to the model.
        chat_model: Ollama chat model override (default qwen2.5vl:7b).
    Returns:
        Dict with answer, citations, model used, and retrieval errors.
    """
    ask_mod = _ask_module()
    import json as _json  # noqa: E402

    conv_history = None
    if history:
        try:
            conv_history = _json.loads(history)
        except _json.JSONDecodeError:
            return {"ok": False, "error": "history must be a JSON array of {role,content}"}

    config = ask_mod.AskRequestConfig(
        query=query,
        systems=[s.strip() for s in systems.split(",")] if systems else None,
        conversation_history=conv_history,
        preset=preset,
        limit=limit,
        per_collection_limit=per_collection_limit,
        context_chars=context_chars,
        chat_model=chat_model or "qwen2.5vl:7b",
    )
    try:
        response = ask_mod.ask_everything(config)
    except ask_mod.AskError as exc:  # type: ignore[attr-defined]
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"Ask failed: {exc}"}

    return {
        "ok": True,
        "query": response.get("query"),
        "model": response.get("model"),
        "answer": response.get("answer"),
        "citations": response.get("citations", []),
        "retrieval_errors": response.get("retrieval_errors", []),
    }


@mcp.tool()
def ingest(
    claude: str | None = None,
    claude_memories: str | None = None,
    gemini: str | None = None,
    chatgpt: str | None = None,
    db: str | None = None,
    dry_run: bool = False,
) -> dict:
    """(Re)ingest chat exports into the UnifiedChatRAG archive.

    Parses Claude conversations, Claude memories.json, Gemini Takeout
    "Conversation History", and ChatGPT/OpenAI exports into normalized
    SQLite records. Safe to re-run; unchanged messages are skipped.
    Falls back to the project's default export folders when a path is
    omitted.

    Args:
        claude: Path to Claude conversations.json.
        claude_memories: Path to Claude memories.json.
        gemini: Path to Gemini "Conversation History" folder.
        chatgpt: Path to ChatGPT conversations.json or sharded export dir.
        db: SQLite DB path (default data/archive.sqlite3).
        dry_run: Parse and validate without writing.
    Returns:
        Ingest summary with parsed/inserted counts per source.
    """
    ing = _ingest_module()
    try:
        result = ing.run_ingest(
            db=db or DEFAULT_DB,
            claude=claude or DEFAULT_CLAUDE,
            claude_memories=claude_memories or DEFAULT_CLAUDE_MEMORIES,
            gemini=gemini or DEFAULT_GEMINI,
            chatgpt=chatgpt or DEFAULT_CHATGPT,
            dry_run=dry_run,
            emit_logs=False,
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"Ingest failed: {exc}"}
    return {"ok": True, "result": result}


@mcp.tool()
def stats() -> dict:
    """Index health: SQLite message counts, embedding-tracker stats, and
    Qdrant collection stats/freshness for chat_archive."""
    fed = _fed_module()
    from vector_store import get_client, collection_stats  # noqa: E402

    qdrant = get_client(url="http://localhost:6333")
    try:
        qdrant_stats = collection_stats(qdrant)
    except Exception as exc:  # noqa: BLE001
        qdrant_stats = {"error": str(exc)}

    db_path = DEFAULT_DB
    try:
        db_mod = _db_module()
        sqlite_stats = db_mod.get_stats(db_path)
        from embedding_tracker import tracker_stats  # noqa: E402

        embed_stats = tracker_stats(db_path)
    except Exception as exc:  # noqa: BLE001
        sqlite_stats = {}
        embed_stats = {"error": str(exc)}

    return {
        "ok": True,
        "db": sqlite_stats,
        "embeddings": embed_stats,
        "qdrant": qdrant_stats,
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")

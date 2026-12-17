# unifiedchatrag-mcp

MCP stdio server wrapping UnifiedChatRAG modules for Hermes Agent.

Exposes UnifiedChatRAG's `ask`, `federated_search`, `ingest`, and `stats`
modules as native stdio MCP tools so Hermes Agent can call them from any
conversation — no HTTP hop, in-process.

## Tools

| Tool | Purpose |
|------|---------|
| `search` | Semantic search across Claude / Gemini / ChatGPT memories plus linked local collections (vault, code, podcasts). |
| `ask` | Cited RAG answer from consolidated memories via a local Ollama chat model. |
| `ingest` | (Re)ingest chat exports (Claude, Gemini Takeout, ChatGPT) into the normalized SQLite archive. |
| `stats` | Index health: SQLite counts, embedding-tracker stats, Qdrant collection freshness. |

## Configuration

All paths are driven by environment variables — nothing is hardcoded, so no
machine-specific paths or usernames live in the source.

| Variable | Meaning | Default |
|----------|---------|---------|
| `UCR_ROOT` | UnifiedChatRAG install root | `$HOME/virtualenvs/unifiedchatrag` |
| `UCR_VENV_SITE` | UCR venv site-packages dir | `<UCR_ROOT>/venv/lib/pythonX.Y/site-packages` |
| `DEFAULT_CLAUDE` | Claude conversations.json | `<UCR_ROOT>/data/claude-data-01/conversations.json` |
| `DEFAULT_CLAUDE_MEMORIES` | Claude memories.json | `<UCR_ROOT>/data/claude-data-01/memories.json` |
| `DEFAULT_GEMINI` | Gemini "Conversation History" folder | `<UCR_ROOT>/data/gemini-data-01/...` |
| `DEFAULT_CHATGPT` | ChatGPT export dir | `<UCR_ROOT>/data/openai` |
| `DEFAULT_DB` | SQLite archive path | `<UCR_ROOT>/data/archive.sqlite3` |

Copy `.env.example` to `.env` and adjust for your machine. `.env` is
gitignored — never commit it.

## Install & run

```bash
git clone https://github.com/sai009/unifiedchatrag-mcp.git
cd unifiedchatrag-mcp
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # edit UCR_ROOT to your UnifiedChatRAG path
python server.py
```

The server speaks stdio MCP, so point Hermes at it:

```json
{
  "mcpServers": {
    "unifiedchatrag": {
      "command": "/absolute/path/to/unifiedchatrag-mcp/venv/bin/python",
      "args": ["/absolute/path/to/unifiedchatrag-mcp/server.py"]
    }
  }
}
```

## Security

- No API keys, tokens, or credentials are stored in this repo.
- Qdrant/Ollama connect to `localhost` only; no remote endpoints are hardcoded.
- `.env`, `venv/`, and `__pycache__/` are gitignored.
- See [`SECURITY.md`](SECURITY.md) for the disclosure policy.

## Requirements

- Python 3.10+
- `mcp` (see `requirements.txt`)
- A local UnifiedChatRAG installation (`ask_everything`, `federated_search`,
  `ingest`, `db`, `vector_store`, `embedding_tracker` modules importable).

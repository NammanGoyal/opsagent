# opsagent

A small tool-calling AI agent for ops/support questions. It answers things like *"What was the root cause of
the latest SEV1 incident, and which runbook should we follow?"* by calling three tools:

| Tool | What it does |
| --- | --- |
| `sql_query` | Read-only SQL over a seeded SQLite incidents DB (`services`, `incidents`) |
| `search_logs` | Substring search over per-service log files, filter by service/level |
| `lookup_runbook` | Keyword-scored lookup over markdown runbooks |

The same tools are exposed two ways:

- **FastAPI service** — `POST /ask` runs the agent loop and returns the answer plus a trace of every tool call.
- **MCP server** — built with the official `mcp` Python SDK (v2 `MCPServer`), over stdio or Streamable HTTP, so
  any MCP client (Claude Desktop, IDEs) can call the tools directly.

The LLM is pluggable: an **OpenAI-compatible HTTP client** (OpenAI, Ollama, vLLM, LM Studio…) or a
**deterministic offline provider** used by tests, the eval, and CI. No API key is needed to run anything here.

```
            ┌────────────── FastAPI (/ask) ──────────────┐
question ──►│ Agent loop: model → tool calls → results → │──► answer + tool trace
            │ model … until answer / max steps / timeout │
            └───────┬──────────────────────────┬─────────┘
                    │ LLMProvider              │ ToolRegistry (validation, timeouts)
        ┌───────────┴──────────┐     ┌─────────┴───────────────────────────┐
        │ OpenAICompatProvider │     │ sql_query │ search_logs │ runbook   │
        │ OfflineProvider      │     └─────────▲───────────────────────────┘
        └──────────────────────┘               │ same registry
                                     MCP server (stdio / Streamable HTTP)
```

## Guardrails

- **Read-only SQL, three independent layers:** (1) text check — one statement, must start with `SELECT`/`WITH`;
  (2) the SQLite connection is opened with `mode=ro`; (3) an SQLite authorizer denies every action except
  SELECT/READ/FUNCTION/RECURSIVE. A test sends `WITH x AS (SELECT 1) DELETE FROM incidents` (passes layer 1) and
  checks it is still blocked and the row count is unchanged.
- **Query deadline + row cap:** a progress handler cancels a query inside SQLite once it runs past the tool
  timeout (tested with an infinite recursive CTE); results are capped at 50 rows with a `truncated` flag.
- **Max tool steps:** the agent stops after `OPSAGENT_MAX_STEPS` (default 5) model turns.
- **Timeouts:** per tool call (`OPSAGENT_TOOL_TIMEOUT_S`, default 5s), per LLM HTTP request, and a total budget
  per question (`OPSAGENT_REQUEST_TIMEOUT_S`, default 60s).
- **Errors are data:** guardrail rejections and tool failures go back to the model as `{"ok": false, "error": …}`
  so it can recover; unexpected exceptions only expose the exception type, not its message.

## Quickstart

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pytest -q                                   # tests
python -m opsagent.evaluation               # eval report
uvicorn opsagent.api:create_app --factory   # API on :8000 (offline provider, DB seeded into var/)
opsagent-mcp                                # MCP server over stdio
```

Ask a question:

```bash
curl -s -X POST localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question":"What was the root cause of the latest SEV1 incident, and which runbook should we follow?"}'
```

Real response from the Docker stack (trace shortened):

```json
{"answer": "Most recent SEV1 incident: #14 \"Payment API 5xx errors\" (payments, SEV1, open, started 2026-11-29T18:20:00Z); root cause: database connection pool exhausted. Runbook: Database connection pool exhaustion (db-connection-pool). First steps: (1) Confirm saturation: ...",
 "stopped_reason": "answered", "steps": 3,
 "tool_calls": [{"step": 1, "name": "sql_query", "arguments": {"query": "SELECT id, title, ... WHERE severity = 'SEV1' ORDER BY started_at DESC LIMIT 1"}, "ok": true, ...},
                {"step": 2, "name": "lookup_runbook", "arguments": {"topic": "database connection pool exhausted"}, "ok": true, ...}]}
```

Other endpoints: `GET /health`, `GET /tools` (OpenAI function specs), `POST /tools/{name}` with
`{"arguments": {...}}` to call a tool directly (400 with the guardrail message on rejection).

### Using a real model

```bash
export OPSAGENT_LLM_PROVIDER=openai
export OPENAI_BASE_URL=http://localhost:11434/v1   # Ollama; or https://api.openai.com/v1
export OPENAI_MODEL=llama3.1                       # any model with tool-calling support
export OPENAI_API_KEY=...                          # if the endpoint needs one
python -m opsagent.evaluation --provider openai
```

### MCP

Claude Desktop config (`claude_desktop_config.json`):

```json
{"mcpServers": {"opsagent": {"command": "/path/to/.venv/bin/opsagent-mcp",
                             "env": {"OPSAGENT_DB_PATH": "/path/to/opsagent/var/incidents.db"}}}}
```

Or over HTTP: `opsagent-mcp --http --port 8001` serves Streamable HTTP at `http://127.0.0.1:8001/mcp`.

### Docker

```bash
docker compose up --build    # api on :8000, MCP (Streamable HTTP) on :8001/mcp
```

## Measured results

All numbers below come from commands run on a MacBook (Apple Silicon, macOS, Python 3.13.5).

**Tests** — `pytest -q`:

```
64 passed in 2.25s
```

64 tests: SQL guardrails (including a write hidden in a CTE and a runaway query), log/runbook tools,
registry validation and timeouts, the OpenAI-compatible client against `httpx.MockTransport`, the agent loop
(max steps, timeout, LLM failure, chained tool calls), the FastAPI endpoints via `TestClient`, and the MCP
server via the SDK's in-process client **and** a real `python -m opsagent.mcp_server` stdio subprocess.

**Eval** — `python -m opsagent.evaluation` (36 questions in `eval/questions.jsonl`, offline provider):

```
provider: offline   cases: 36
tool-selection accuracy: 94.4%
answer accuracy:         94.4%
both correct:            94.4%
mean steps: 2.0   latency p50: 0.21 ms   max: 1.58 ms

by category:
  guardrail     n=4   tools=100%  answers=100%
  logs          n=6   tools=100%  answers=100%
  multi         n=4   tools=100%  answers=100%
  out_of_scope  n=2   tools=100%  answers=100%
  paraphrase    n=2   tools=0%  answers=0%
  runbook       n=5   tools=100%  answers=100%
  sql           n=13  tools=100%  answers=100%
```

How to read this honestly:

- The offline provider is a **keyword rule set written alongside these questions**, so its score mostly shows
  the harness and tools work end to end. It is not a measure of LLM quality.
- The two failures are the `paraphrase` cases (*"Is anything currently broken in payments?"*, *"Who should I
  page about checkout?"*). They have no trigger keyword, so the rules decline. They are left in on purpose: they
  show where a real model is needed.
- Expected answers were computed with direct SQL against the seeded DB and `grep` over the logs, not by running
  the agent.
- Latency is for the offline provider (no network), so it measures loop + tool overhead only.

**Docker** — `docker compose build` and `docker compose up -d` ran locally; `/health`, `/ask`, a rejected
`DELETE` via `/tools/sql_query` (HTTP 400), and MCP `list_tools`/`call_tool` against `http://localhost:8001/mcp`
were checked by hand.

### Not run

- **GitHub Actions** (`.github/workflows/ci.yml`: pytest on Python 3.12/3.13, eval with
  `--min-tool-accuracy 0.9`, `docker build`) has not run; the repo has not been pushed.
- **The OpenAI-compatible provider has not been evaluated against a real model.** It is covered by unit tests
  against a mocked HTTP transport only. No eval numbers exist for it.
- Only SQLite is implemented; there is no Postgres backend.

## Layout

```
src/opsagent/
  agent.py          agent loop + guardrails (max steps, time budget)
  api.py            FastAPI app factory
  mcp_server.py     MCP server (stdio / Streamable HTTP)
  evaluation.py     eval harness
  config.py         env-var settings
  db.py             SQLite schema + seed data
  tools/            sql.py, logs.py, runbooks.py, base.py (registry, validation, timeouts)
  llm/              base.py (types), openai_compat.py, offline.py
  data/             sample logs and runbooks
eval/questions.jsonl
tests/
```

## Design notes

- **No LangChain.** The loop is ~40 lines; owning it keeps guardrails and the trace explicit and testable.
- **One registry, two front ends.** API and MCP both call `ToolRegistry`, so validation and guardrails can't drift.
- **Offline provider speaks the real protocol.** It returns `tool_calls` one turn at a time and reads tool
  results back from the message history, so the agent loop under test is the same one a real model drives.

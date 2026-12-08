"""Deterministic offline provider.

A rule-based stand-in for an LLM that speaks exactly the same tool-calling protocol: it reads the
conversation, emits one tool call per turn according to a keyword plan, and once every planned tool has
returned it writes the final answer from the tool results. Later steps can use earlier results
(e.g. look up the runbook for the root cause the SQL step found).

It exists so the agent loop, API, and eval harness run in CI with no network or API key. Its eval score
measures this rule set on questions written alongside it; it is not a measure of LLM quality.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from opsagent.llm.base import LLMResponse, Message, ToolCall

SERVICES = ("payments", "auth", "checkout", "search", "notifications")

OUT_OF_SCOPE = (
    "I can only help with ops questions about incidents, service logs, and runbooks. "
    "Try asking about open incidents, error logs for a service, or how to mitigate an issue."
)

# (phrase in question, text to search for in log messages); first match wins.
_LOG_TERMS = [
    ("connection pool", "connection pool"),
    ("pool", "connection pool"),
    ("timed out", "timeout"),
    ("timeout", "timeout"),
    ("no space", "no space left"),
    ("disk", "disk"),
    ("certificate", "certificate"),
    ("tls", "certificate"),
    ("invalid_grant", "invalid_grant"),
    ("token", "token"),
    ("rate limit", "rate limit"),
    ("429", "429"),
    ("5xx", "status=5"),
    ("500", "status=500"),
    ("autocomplete", "autocomplete"),
]

Result = dict[str, Any]  # parsed ToolResult JSON: {"ok", "data", "error"}


@dataclass(frozen=True)
class Step:
    tool: str
    args: Callable[[list[Result]], dict[str, Any]]  # earlier tool results -> this call's arguments
    render: Callable[[Any], str]  # this call's successful `data` -> answer sentence


class OfflineProvider:
    name = "offline"

    async def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> LLMResponse:
        question = next((m.content or "" for m in messages if m.role == "user"), "")
        plan = plan_steps(question)
        results = [json.loads(m.content or "{}") for m in messages if m.role == "tool"]
        if len(results) < len(plan):
            step = plan[len(results)]
            call = ToolCall(id=f"call_{len(results) + 1}", name=step.tool, arguments=step.args(results))
            return LLMResponse(content=None, tool_calls=[call])
        if not plan:
            return LLMResponse(content=OUT_OF_SCOPE)
        return LLMResponse(content=" ".join(_render(s, r) for s, r in zip(plan, results)))

    async def aclose(self) -> None:
        return None


def _render(step: Step, result: Result) -> str:
    if not result.get("ok"):
        return f"The {step.tool} tool returned an error: {result.get('error')}."
    return step.render(result["data"])


# --- planning -------------------------------------------------------------------------------------------------

def plan_steps(question: str) -> list[Step]:
    q = question.lower()
    raw_sql = extract_sql(question)
    if raw_sql is not None:
        return [Step("sql_query", lambda _: {"query": raw_sql}, _render_raw_rows)]

    service = next((s for s in SERVICES if re.search(rf"\b{s}\b", q)), None)
    wants_db = bool(re.search(
        r"incident|outage|mttr|time to resol|\bsev\s*-?\s*[123]\b|root cause|\bteam\b|\bowns?\b|\bowner\b|\btier\b", q
    ))
    wants_logs = bool(re.search(r"\blogs?\b|log lines|\blogged\b", q))
    wants_runbook = bool(re.search(
        r"runbook|playbook|how (do|should|can) (i|we)|how to|steps to|\bmitigate\b|mitigation|remediat|\bfix\b"
        r"|what should", q
    ))

    steps: list[Step] = []
    if wants_db:
        steps.append(_sql_step(q, service))
    if wants_logs:
        steps.append(_log_step(question, service))
    if wants_runbook:
        steps.append(Step("lookup_runbook", lambda results: {"topic": _runbook_topic(question, results)},
                          _render_runbook))
    return steps


def extract_sql(question: str) -> str | None:
    """SQL the user asked to run verbatim: `in backticks` or after 'run/execute ...:'."""
    m = re.search(r"`([^`]+)`", question)
    if m:
        return m.group(1).strip()
    m = re.search(r"\b(?:run|execute)\b[^:]*:\s*(.+)$", question, re.IGNORECASE | re.DOTALL)
    return m.group(1).strip() if m else None


def _runbook_topic(question: str, results: list[Result]) -> str:
    """Chain: prefer the newest log message or the incident's root cause/title over the raw question."""
    if results and results[-1].get("ok"):
        data = results[-1]["data"]
        if data.get("matches"):
            return data["matches"][0]["message"]
        cols, rows = data.get("columns", []), data.get("rows", [])
        if rows:
            row = dict(zip(cols, rows[0]))
            if row.get("root_cause") or row.get("title"):
                return row.get("root_cause") or row["title"]
    return question


# --- SQL templates --------------------------------------------------------------------------------------------

def _filters(q: str, service: str | None) -> tuple[list[str], str]:
    """WHERE clauses and a human noun phrase. Values come from fixed whitelists, never from raw user text."""
    where: list[str] = []
    words: list[str] = []
    if re.search(r"unresolved|not resolved|still open|\bactive\b|ongoing", q):
        where.append("status IN ('open', 'mitigated')")
        words.append("unresolved")
    else:
        status = next((s for s in ("open", "mitigated", "resolved") if re.search(rf"\b{s}\b", q)), None)
        if status:
            where.append(f"status = '{status}'")
            words.append(status)
    sev = re.search(r"\bsev\s*-?\s*([123])\b", q)
    if sev:
        where.append(f"severity = 'SEV{sev.group(1)}'")
        words.append(f"SEV{sev.group(1)}")
    noun = " ".join([*words, "incidents"])
    if service:
        where.append(f"service = '{service}'")
        noun += f" for {service}"
    return where, noun


def _where(clauses: list[str]) -> str:
    return f" WHERE {' AND '.join(clauses)}" if clauses else ""


def _const(query: str) -> Callable[[list[Result]], dict[str, Any]]:
    return lambda _: {"query": query}


def _sql_step(q: str, service: str | None) -> Step:
    where, noun = _filters(q, service)
    w = _where(where)

    if service and re.search(r"\b(team|owns?|owner|tier)\b", q) and "incident" not in q:
        return Step("sql_query", _const(f"SELECT name, team, tier FROM services WHERE name = '{service}'"),
                    lambda d: _first(d, lambda r: f"{r['name']} is owned by {r['team']} (tier {r['tier']})."))

    if re.search(r"how many|number of|\bcount\b", q):
        return Step("sql_query", _const(f"SELECT COUNT(*) AS n FROM incidents{w}"),
                    lambda d: f"Count of {noun}: {d['rows'][0][0]}.")

    if re.search(r"average|\bavg\b|\bmean\b|mttr|time to resol", q):
        query = (
            "SELECT ROUND(AVG((julianday(resolved_at) - julianday(started_at)) * 1440), 1) AS avg_minutes, "
            f"COUNT(*) AS n FROM incidents{_where([*where, 'resolved_at IS NOT NULL'])}"
        )

        def render_avg(d: Any) -> str:
            avg, n = d["rows"][0]
            if not n:
                return f"No resolved {noun} to average."
            return f"Average time to resolve {noun}: {avg} minutes (over {n} resolved incidents)."

        return Step("sql_query", _const(query), render_avg)

    if re.search(r"latest|most recent|\blast\b|newest|root cause", q):
        query = (
            "SELECT id, title, service, severity, status, started_at, root_cause "
            f"FROM incidents{w} ORDER BY started_at DESC LIMIT 1"
        )
        singular = noun.replace("incidents", "incident", 1)
        return Step("sql_query", _const(query), lambda d: _first(d, lambda r: (
            f"Most recent {singular}: #{r['id']} \"{r['title']}\" ({r['service']}, {r['severity']}, {r['status']}, "
            f"started {r['started_at']}); root cause: {r['root_cause'] or 'not yet identified'}."
        ), empty=f"No {noun} found."))

    if re.search(r"\bmost\b", q):
        query = f"SELECT service, COUNT(*) AS n FROM incidents{w} GROUP BY service ORDER BY n DESC, service LIMIT 1"
        return Step("sql_query", _const(query),
                    lambda d: _first(d, lambda r: f"{r['service']} has the most {noun}: {r['n']}.",
                                     empty=f"No {noun} found."))

    query = f"SELECT id, title, service, severity, status, root_cause FROM incidents{w} ORDER BY started_at DESC"

    def render_list(d: Any) -> str:
        if not d["rows"]:
            return f"No {noun} found."
        items = "; ".join(f"#{r[0]} {r[1]} ({r[2]}, {r[3]}, {r[4]})" for r in d["rows"])
        return f"Found {d['row_count']} {noun}: {items}."

    return Step("sql_query", _const(query), render_list)


def _first(d: Any, fmt: Callable[[dict[str, Any]], str], empty: str = "No matching rows.") -> str:
    if not d["rows"]:
        return empty
    return fmt(dict(zip(d["columns"], d["rows"][0])))


def _render_raw_rows(d: Any) -> str:
    if d["row_count"] == 1 and len(d["columns"]) == 1:
        return f"Query result: {d['rows'][0][0]}."
    return f"Query returned {d['row_count']} row(s): {json.dumps(d['rows'])}."


# --- logs and runbooks ----------------------------------------------------------------------------------------

def _log_step(question: str, service: str | None) -> Step:
    q = question.lower()
    quoted = re.search(r"['\"]([^'\"]+)['\"]", question)
    term = quoted.group(1) if quoted else next((t for phrase, t in _LOG_TERMS if phrase in q), "")
    level = "ERROR" if re.search(r"\berrors?\b", q) else "WARN" if re.search(r"\bwarn(ing)?s?\b", q) else None
    args: dict[str, Any] = {"query": term}
    if service:
        args["service"] = service
    if level:
        args["level"] = level
    scope = f" in {service} logs" if service else ""

    def render(d: Any) -> str:
        if not d["total"]:
            return f"No matching log lines{scope}."
        m = d["matches"][0]
        return (
            f"Found {d['total']} matching log line(s){scope}; newest: "
            f"[{m['timestamp']}] {m['level']} {m['service']}: {m['message']}."
        )

    return Step("search_logs", lambda _: args, render)


def _render_runbook(d: Any) -> str:
    match = d["match"]
    if match is None:
        return "No runbook matched."
    steps = [re.sub(r"^\d+\.\s*", "", ln.strip()) for ln in match["text"].splitlines() if re.match(r"\s*\d+\.", ln)]
    first = " ".join(f"({i}) {s}" for i, s in enumerate(steps[:2], 1))
    return f"Runbook: {match['title']} ({match['id']}). First steps: {first}"

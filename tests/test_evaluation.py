from __future__ import annotations

from pathlib import Path

from opsagent.agent import Agent
from opsagent.evaluation import Case, CaseResult, load_cases, run_cases, summarize
from opsagent.llm import OfflineProvider

QUESTIONS = Path(__file__).parent.parent / "eval" / "questions.jsonl"


def _result(expected_tools, tools, expected_text, answer):
    case = Case("x", "sql", "q", expected_tools, expected_text)
    return CaseResult(case, tools, answer, "answered", 2, 1.0)


def test_scoring_rules():
    assert _result(["sql_query"], ["sql_query"], ["Payments"], "payments has 5").answer_ok  # case-insensitive
    assert not _result(["sql_query"], ["sql_query"], ["5", "payments"], "5 incidents").answer_ok  # all required
    # tool selection is an exact, ordered match: extra or reordered calls count as wrong
    assert not _result(["sql_query"], ["sql_query", "lookup_runbook"], [], "").tool_ok
    assert not _result(["sql_query", "search_logs"], ["search_logs", "sql_query"], [], "").tool_ok


def test_summarize_counts_and_failures():
    results = [
        _result(["sql_query"], ["sql_query"], ["4"], "4"),
        _result(["sql_query"], [], ["4"], "no"),
    ]
    s = summarize(results)
    assert s["tool_selection_accuracy"] == 0.5 and s["answer_accuracy"] == 0.5 and s["both_correct"] == 0.5
    assert len(s["failures"]) == 1 and s["by_category"]["sql"]["cases"] == 2


def test_question_file_is_well_formed(registry):
    cases = load_cases(QUESTIONS)
    assert 20 <= len(cases) <= 40
    for c in cases:
        assert set(c.expected_tools) <= set(registry.names), c.id
        assert c.expected_answer_contains, c.id


async def test_offline_eval_regression_floor(registry):
    """Guards the offline rules against regressions; the exact numbers are reported by the eval script."""
    s = summarize(await run_cases(Agent(OfflineProvider(), registry), load_cases(QUESTIONS)))
    assert s["tool_selection_accuracy"] >= 0.9
    assert s["answer_accuracy"] >= 0.9
    assert s["by_category"]["guardrail"]["answer_accuracy"] == 1.0

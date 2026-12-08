"""Eval harness: run scripted questions through the agent and score tool selection and answers.

    python -m opsagent.evaluation                       # offline provider, eval/questions.jsonl
    python -m opsagent.evaluation --provider openai     # any OpenAI-compatible endpoint (OPENAI_* env vars)

Metrics:
- tool-selection accuracy: the ordered list of tool names called equals `expected_tools` exactly.
- answer accuracy: every string in `expected_answer_contains` appears in the answer (case-insensitive).
Each run seeds a fresh database in a temp dir so results don't depend on local state.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from opsagent.agent import Agent
from opsagent.config import Settings
from opsagent.db import ensure_db
from opsagent.llm import make_provider
from opsagent.tools import build_registry


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    question: str
    expected_tools: list[str]
    expected_answer_contains: list[str]


@dataclass(frozen=True)
class CaseResult:
    case: Case
    tools: list[str]
    answer: str
    stopped_reason: str
    steps: int
    latency_ms: float

    @property
    def tool_ok(self) -> bool:
        return self.tools == self.case.expected_tools

    @property
    def answer_ok(self) -> bool:
        answer = self.answer.lower()
        return all(s.lower() in answer for s in self.case.expected_answer_contains)


def load_cases(path: Path) -> list[Case]:
    cases = []
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                cases.append(Case(**json.loads(line)))
    if len({c.id for c in cases}) != len(cases):
        raise ValueError("duplicate case ids")
    return cases


async def run_cases(agent: Agent, cases: list[Case]) -> list[CaseResult]:
    results = []
    for case in cases:  # sequential: keeps latency numbers honest and respects provider rate limits
        start = time.perf_counter()
        r = await agent.run(case.question)
        results.append(CaseResult(
            case, [c.name for c in r.tool_calls], r.answer, r.stopped_reason, r.steps,
            (time.perf_counter() - start) * 1000,
        ))
    return results


def summarize(results: list[CaseResult]) -> dict[str, Any]:
    n = len(results)
    latencies = sorted(r.latency_ms for r in results)
    by_cat: dict[str, list[CaseResult]] = defaultdict(list)
    for r in results:
        by_cat[r.case.category].append(r)
    return {
        "cases": n,
        "tool_selection_accuracy": round(sum(r.tool_ok for r in results) / n, 3),
        "answer_accuracy": round(sum(r.answer_ok for r in results) / n, 3),
        "both_correct": round(sum(r.tool_ok and r.answer_ok for r in results) / n, 3),
        "mean_steps": round(statistics.fmean(r.steps for r in results), 2),
        "latency_ms_p50": round(statistics.median(latencies), 2),
        "latency_ms_max": round(latencies[-1], 2),
        "by_category": {
            cat: {
                "cases": len(rs),
                "tool_selection_accuracy": round(sum(r.tool_ok for r in rs) / len(rs), 3),
                "answer_accuracy": round(sum(r.answer_ok for r in rs) / len(rs), 3),
            }
            for cat, rs in sorted(by_cat.items())
        },
        "failures": [
            {"id": r.case.id, "question": r.case.question, "expected_tools": r.case.expected_tools,
             "tools": r.tools, "answer": r.answer}
            for r in results if not (r.tool_ok and r.answer_ok)
        ],
    }


def _print_report(provider: str, summary: dict[str, Any]) -> None:
    print(f"provider: {provider}   cases: {summary['cases']}")
    print(f"tool-selection accuracy: {summary['tool_selection_accuracy']:.1%}")
    print(f"answer accuracy:         {summary['answer_accuracy']:.1%}")
    print(f"both correct:            {summary['both_correct']:.1%}")
    print(f"mean steps: {summary['mean_steps']}   latency p50: {summary['latency_ms_p50']} ms   "
          f"max: {summary['latency_ms_max']} ms")
    print("\nby category:")
    for cat, m in summary["by_category"].items():
        print(f"  {cat:<13} n={m['cases']:<3} tools={m['tool_selection_accuracy']:.0%}  "
              f"answers={m['answer_accuracy']:.0%}")
    if summary["failures"]:
        print("\nfailures:")
        for f in summary["failures"]:
            print(f"  {f['id']}: {f['question']}")
            print(f"      expected tools {f['expected_tools']}, got {f['tools']}")
            print(f"      answer: {f['answer'][:160]}")


async def _amain(args: argparse.Namespace) -> dict[str, Any]:
    settings = Settings.from_env()
    if args.provider:
        settings = replace(settings, llm_provider=args.provider)
    with tempfile.TemporaryDirectory() as tmp:
        settings = replace(settings, db_path=Path(tmp) / "incidents.db")
        ensure_db(settings.db_path)
        provider = make_provider(settings)
        agent = Agent(provider, build_registry(settings), max_steps=settings.max_steps,
                      timeout_s=settings.request_timeout_s)
        try:
            results = await run_cases(agent, load_cases(args.questions))
        finally:
            await provider.aclose()
    summary = summarize(results)
    _print_report(settings.llm_provider, summary)
    if args.json:
        Path(args.json).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the opsagent eval set")
    parser.add_argument("--questions", type=Path, default=Path("eval/questions.jsonl"))
    parser.add_argument("--provider", choices=["offline", "openai"], help="override OPSAGENT_LLM_PROVIDER")
    parser.add_argument("--json", help="also write the summary as JSON to this path")
    parser.add_argument("--min-tool-accuracy", type=float, default=0.0,
                        help="exit 1 if tool-selection accuracy is below this (for CI)")
    args = parser.parse_args(argv)
    summary = asyncio.run(_amain(args))
    if summary["tool_selection_accuracy"] < args.min_tool_accuracy:
        sys.exit(1)


if __name__ == "__main__":
    main()

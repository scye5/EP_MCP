"""Evaluate the EP MCP task set through an in-memory MCP client session.

Each task lists one or more tool calls with expected statuses and field checks.
The runner validates arguments against each tool's advertised input schema,
calls the server in its bundled fixture mode, and reports four metrics:

- tool_call_success_rate
- data_correctness
- parameter_extraction_rate (offline schema-validation proxy)
- end_to_end_success_rate

All task inputs come from the local task file; no model or network service is
called. Results are fixture replays, not live EP or archive data.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.shared.memory import create_connected_server_and_client_session

from ep_mcp.config import ServerConfig
from ep_mcp.server import open_server

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TASKS = ROOT / "benchmarks" / "task_set" / "tasks.json"


def resolve_path(body: Any, path: str) -> tuple[bool, Any]:
    """Resolve a dotted path with numeric list indexes."""
    current = body
    for part in path.split("."):
        if isinstance(current, dict):
            if part not in current:
                return False, None
            current = current[part]
        elif isinstance(current, list):
            try:
                index = int(part)
            except ValueError:
                return False, None
            if index < 0 or index >= len(current):
                return False, None
            current = current[index]
        else:
            return False, None
    return True, current


def evaluate_check(body: Any, check: dict[str, Any]) -> tuple[bool, str]:
    path = check["path"]
    found, value = resolve_path(body, path)
    if "exists" in check:
        present = found and value is not None
        passed = present == check["exists"]
        return passed, f"{path} exists={present} (expected {check['exists']})"
    if not found:
        return False, f"{path} is missing"
    if "equals" in check:
        passed = value == check["equals"]
        return passed, f"{path}={value!r} (expected {check['equals']!r})"
    if "length" in check:
        passed = isinstance(value, (list, dict, str)) and len(value) == check["length"]
        return (
            passed,
            f"{path} length={len(value) if hasattr(value, '__len__') else 'n/a'} (expected {check['length']})",
        )
    if "min_length" in check:
        passed = (
            isinstance(value, (list, dict, str)) and len(value) >= check["min_length"]
        )
        return (
            passed,
            f"{path} length={len(value) if hasattr(value, '__len__') else 'n/a'} (expected >= {check['min_length']})",
        )
    if "min_value" in check:
        passed = isinstance(value, (int, float)) and value >= check["min_value"]
        return passed, f"{path}={value!r} (expected >= {check['min_value']})"
    return False, f"unsupported check for {path}: {check}"


def validate_arguments(
    schema: dict[str, Any], arguments: dict[str, Any]
) -> tuple[bool, list[str]]:
    validator = Draft202012Validator(schema)
    errors = sorted(
        validator.iter_errors(arguments), key=lambda error: list(error.absolute_path)
    )
    return not errors, [error.message for error in errors]


async def evaluate_tasks(
    task_set: dict[str, Any], config: ServerConfig | None = None
) -> dict[str, Any]:
    async with (
        open_server(config or ServerConfig(ep_mode="fixture", archive_mode="fixture")) as server,
        create_connected_server_and_client_session(server) as client,
    ):
        return await _evaluate_with_session(client, task_set)


async def _evaluate_with_session(
    client: ClientSession, task_set: dict[str, Any]
) -> dict[str, Any]:
    tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    task_results: list[dict[str, Any]] = []
    totals = {
        "steps": 0,
        "steps_passed": 0,
        "checks": 0,
        "checks_passed": 0,
        "schema_checks": 0,
        "schema_matches": 0,
        "tasks": 0,
        "tasks_passed": 0,
    }
    groups: dict[str, dict[str, Any]] = {}

    for task in task_set["tasks"]:
        group = task["group"]
        group_stats = groups.setdefault(
            group,
            {
                "tasks": 0,
                "tasks_passed": 0,
                "steps": 0,
                "steps_passed": 0,
                "checks": 0,
                "checks_passed": 0,
                "schema_checks": 0,
                "schema_matches": 0,
            },
        )
        step_results: list[dict[str, Any]] = []
        for step in task["steps"]:
            tool_name = step["tool"]
            arguments = step.get("arguments", {})
            expect = step["expect"]
            expected_statuses = expect["status"]
            expected_error = expect.get(
                "is_error", "invalid_input" in expected_statuses
            )
            expected_schema_valid = expect.get("schema_valid", True)

            tool = tools.get(tool_name)
            if tool is None:
                step_results.append(
                    {
                        "tool": tool_name,
                        "arguments": arguments,
                        "passed": False,
                        "error": f"tool {tool_name} is not registered",
                        "checks_total": 0,
                        "checks_passed": 0,
                    }
                )
                totals["steps"] += 1
                group_stats["steps"] += 1
                totals["schema_checks"] += 1
                group_stats["schema_checks"] += 1
                continue

            schema_valid, schema_errors = validate_arguments(
                tool.inputSchema, arguments
            )
            schema_match = schema_valid == expected_schema_valid
            reply = await client.call_tool(tool_name, arguments)
            body = reply.structuredContent or {}
            status = body.get("status")
            call_success = (
                status in expected_statuses and reply.isError == expected_error
            )

            checks = expect.get("checks", [])
            check_details = [evaluate_check(body, check) for check in checks]
            checks_passed = sum(1 for passed, _ in check_details if passed)
            step_passed = call_success and schema_match and checks_passed == len(checks)

            totals["steps"] += 1
            totals["steps_passed"] += int(step_passed)
            totals["checks"] += len(checks)
            totals["checks_passed"] += checks_passed
            totals["schema_checks"] += 1
            totals["schema_matches"] += int(schema_match)
            group_stats["steps"] += 1
            group_stats["steps_passed"] += int(step_passed)
            group_stats["checks"] += len(checks)
            group_stats["checks_passed"] += checks_passed
            group_stats["schema_checks"] += 1
            group_stats["schema_matches"] += int(schema_match)

            step_results.append(
                {
                    "tool": tool_name,
                    "arguments": arguments,
                    "status": status,
                    "is_error": reply.isError,
                    "expected_status": expected_statuses,
                    "call_success": call_success,
                    "schema_valid": schema_valid,
                    "schema_expected": expected_schema_valid,
                    "schema_match": schema_match,
                    "schema_errors": schema_errors,
                    "passed": step_passed,
                    "checks_total": len(checks),
                    "checks_passed": checks_passed,
                    "check_details": [
                        {"passed": passed, "detail": detail}
                        for passed, detail in check_details
                    ],
                    "warnings": list(body.get("warnings") or []),
                }
            )

        task_passed = all(step["passed"] for step in step_results)
        totals["tasks"] += 1
        totals["tasks_passed"] += int(task_passed)
        group_stats["tasks"] += 1
        group_stats["tasks_passed"] += int(task_passed)
        task_results.append(
            {
                "id": task["id"],
                "group": group,
                "prompt": task["prompt"],
                "passed": task_passed,
                "steps": step_results,
            }
        )

    def ratio(numerator: int, denominator: int) -> float | None:
        return None if denominator == 0 else numerator / denominator

    metrics = [
        {
            "name": "tool_call_success_rate",
            "value": ratio(totals["steps_passed"], totals["steps"]),
            "numerator": totals["steps_passed"],
            "denominator": totals["steps"],
            "target": 0.95,
            "definition": "步骤级：返回状态符合期望，且错误标志与期望一致（含预期的 invalid_input 分支）。",
        },
        {
            "name": "data_correctness",
            "value": ratio(totals["checks_passed"], totals["checks"]),
            "numerator": totals["checks_passed"],
            "denominator": totals["checks"],
            "target": 0.95,
            "definition": "关键字段一致率：所有步骤内检查项通过比例（含合成标记与 provenance 字段存在性）。",
        },
        {
            "name": "parameter_extraction_rate",
            "value": ratio(totals["schema_matches"], totals["schema_checks"]),
            "numerator": totals["schema_matches"],
            "denominator": totals["schema_checks"],
            "target": None,
            "definition": "参数经工具 inputSchema（JSON Schema 2020-12）校验后与期望有效性一致的比例；离线环境中参数由任务条目给定，属可验证代理。",
        },
        {
            "name": "end_to_end_success_rate",
            "value": ratio(totals["tasks_passed"], totals["tasks"]),
            "numerator": totals["tasks_passed"],
            "denominator": totals["tasks"],
            "target": None,
            "definition": "任务级：一条任务的全部步骤均通过状态、参数与字段检查。",
        },
    ]
    for metric in metrics:
        if metric["target"] is not None:
            metric["passed"] = metric["value"] >= metric["target"]
        else:
            metric["passed"] = None

    group_report = {
        name: {
            "tasks": stats["tasks"],
            "tasks_passed": stats["tasks_passed"],
            "tool_call_success_rate": ratio(stats["steps_passed"], stats["steps"]),
            "data_correctness": ratio(stats["checks_passed"], stats["checks"]),
            "parameter_extraction_rate": ratio(
                stats["schema_matches"], stats["schema_checks"]
            ),
            "end_to_end_success_rate": ratio(stats["tasks_passed"], stats["tasks"]),
        }
        for name, stats in groups.items()
    }

    return {
        "task_set_id": task_set["task_set_id"],
        "version": task_set["version"],
        "synthetic": task_set.get("synthetic", True),
        "evaluated_at": datetime.now(UTC).isoformat(),
        "mode": {"ep_mode": "fixture", "archive_mode": "fixture"},
        "metrics": metrics,
        "groups": group_report,
        "tasks": task_results,
        "notes": [
            "所有任务在本地 fixture 模式下执行，不代表真实 EP 数据或在线服务状态。",
            "参数抽取在当前离线评测中以输入 Schema 校验作为代理；接入 Agent 后可将模型生成的参数直接送入同一检查。",
            "tool_call_success_rate 与 data_correctness 的 0.95 阈值取自申请书摘要；另两项当前只记录结果。",
        ],
    }


def markdown_report(report: dict[str, Any]) -> str:
    lines = [
        "# EP MCP task set evaluation report",
        "",
        f"- task set: `{report['task_set_id']}` version `{report['version']}` (synthetic={report['synthetic']})",
        f"- evaluated at: {report['evaluated_at']}",
        f"- mode: `{report['mode']['ep_mode']}` / `{report['mode']['archive_mode']}`",
        "",
        "## Metrics",
        "",
        "| metric | value | passed/total | target | status | definition |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for metric in report["metrics"]:
        value = "n/a" if metric["value"] is None else f"{metric['value']:.2%}"
        target = "-" if metric["target"] is None else f"{metric['target']:.0%}"
        if metric["passed"] is None:
            status = "-"
        else:
            status = "PASS" if metric["passed"] else "FAIL"
        lines.append(
            f"| {metric['name']} | {value} | {metric['numerator']}/{metric['denominator']} | "
            f"{target} | {status} | {metric['definition']} |"
        )
    lines += [
        "",
        "## Groups",
        "",
        "| group | tasks passed | call success | data correctness | parameter proxy | end-to-end |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for name, stats in report["groups"].items():

        def fmt(value: float | None) -> str:
            return "-" if value is None else f"{value:.2%}"

        lines.append(
            f"| {name} | {stats['tasks_passed']}/{stats['tasks']} | "
            f"{fmt(stats['tool_call_success_rate'])} | {fmt(stats['data_correctness'])} | "
            f"{fmt(stats['parameter_extraction_rate'])} | {fmt(stats['end_to_end_success_rate'])} |"
        )
    lines += [
        "",
        "## Tasks",
        "",
        "| id | group | passed | tools | failed checks |",
        "| --- | --- | --- | --- | --- |",
    ]
    for task in report["tasks"]:
        tools = ", ".join(step["tool"] for step in task["steps"])
        failed = []
        for step in task["steps"]:
            if step.get("error"):
                failed.append(step["error"])
                continue
            if not step["call_success"]:
                failed.append(f"{step['tool']} status={step.get('status')}")
            if not step["schema_match"]:
                failed.append(f"{step['tool']} schema_valid={step['schema_valid']}")
            for item in step["check_details"]:
                if not item["passed"]:
                    failed.append(f"{step['tool']}: {item['detail']}")
        lines.append(
            f"| {task['id']} | {task['group']} | {'yes' if task['passed'] else 'NO'} | "
            f"{tools} | {'; '.join(failed) or '-'} |"
        )
    lines += ["", "## Notes", ""] + [f"- {note}" for note in report["notes"]] + [""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, default=DEFAULT_TASKS)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "benchmarks" / "task_set",
        help="Directory for evaluation_report.json and evaluation_report.md.",
    )
    args = parser.parse_args()
    task_set = json.loads(args.tasks.read_text(encoding="utf-8"))
    report = asyncio.run(evaluate_tasks(task_set))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "evaluation_report.json"
    md_path = args.output_dir / "evaluation_report.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(markdown_report(report), encoding="utf-8")
    for metric in report["metrics"]:
        value = metric["value"]
        shown = "n/a" if value is None else f"{value:.4f}"
        state = (
            "-"
            if metric["passed"] is None
            else ("PASS" if metric["passed"] else "FAIL")
        )
        print(
            f"{state} {metric['name']}: {shown} ({metric['numerator']}/{metric['denominator']})"
        )
    print(f"saved {json_path}")
    print(f"saved {md_path}")
    failed_tasks = [task["id"] for task in report["tasks"] if not task["passed"]]
    below_target = [
        metric["name"] for metric in report["metrics"] if metric["passed"] is False
    ]
    if failed_tasks or below_target:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

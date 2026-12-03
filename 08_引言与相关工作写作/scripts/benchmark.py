#!/usr/bin/env python3
"""Paired no-Skill vs Skill benchmark runner.

The runner measures execution/process outcomes and aggregates independently supplied
blind assessments. It never derives semantic quality from artifacts or gate results.
"""

from __future__ import annotations

import argparse
import json
import math
import shlex
import shutil
import statistics
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from string import Formatter
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple


SCHEMA_VERSION = 1
CONDITIONS = ("baseline", "skill")
CRITERIA = (
    "fidelity",
    "metadata",
    "gap_validity",
    "contribution_support",
    "organization",
    "citation_coverage",
    "language_style",
)
USAGE_FIELDS = (
    "model_requests",
    "input_tokens",
    "output_tokens",
    "retries",
    "manual_corrections",
)
SUCCESS_STATUSES = {"success", "succeeded", "ok", "complete", "completed", "passed"}
PLACEHOLDERS = ("case_dir", "output_dir", "work_dir", "run_dir")


class SetupError(Exception):
    """Invalid input or unsafe benchmark setup."""


class JSONArgumentParser(argparse.ArgumentParser):
    """Report command-line setup errors using the runner's JSON contract."""

    def error(self, message: str) -> None:
        emit(
            sys.stderr,
            {"status": "setup_failed", "error_type": "ArgumentError", "message": message},
        )
        raise SystemExit(2)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def emit(stream: Any, payload: Mapping[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), file=stream)


def write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def load_json_file(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SetupError(f"Cannot read {label} {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise SetupError(f"Invalid JSON in {label} {path}: {exc}") from exc


def parse_config(value: Optional[str]) -> Optional[Dict[str, Any]]:
    if value is None:
        return None
    candidate = value[1:] if value.startswith("@") else value
    if candidate.lstrip().startswith("{"):
        try:
            loaded = json.loads(candidate)
        except json.JSONDecodeError as exc:
            raise SetupError(f"Invalid inline --config JSON: {exc}") from exc
    else:
        loaded = load_json_file(Path(candidate).expanduser().resolve(), "configuration")
    if not isinstance(loaded, dict):
        raise SetupError("--config must be a JSON object or a path to one")
    return loaded


def validate_command_template(command: str, label: str) -> None:
    if not command.strip():
        raise SetupError(f"{label} must not be empty")
    try:
        fields = [field for _, field, _, _ in Formatter().parse(command) if field is not None]
    except ValueError as exc:
        raise SetupError(f"Invalid placeholder syntax in {label}: {exc}") from exc
    for field in fields:
        if field not in PLACEHOLDERS:
            raise SetupError(
                f"Unsupported placeholder {{{field}}} in {label}; "
                f"supported: {', '.join(PLACEHOLDERS)}"
            )


def build_plan(repetitions: int) -> List[Dict[str, Any]]:
    plan: List[Dict[str, Any]] = []
    for repetition in range(1, repetitions + 1):
        order = CONDITIONS if repetition % 2 == 1 else tuple(reversed(CONDITIONS))
        for slot, condition in zip(("a", "b"), order):
            plan.append(
                {
                    "run_id": f"run-{repetition:03d}-{slot}",
                    "pair_id": f"pair-{repetition:03d}",
                    "repetition": repetition,
                    "slot": slot,
                    "condition": condition,
                }
            )
    return plan


def normalize_assessments(raw: Any, valid_run_ids: Iterable[str]) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        raise SetupError("--blind-assessments must contain a JSON list")
    valid_ids = set(valid_run_ids)
    seen: set = set()
    normalized: List[Dict[str, Any]] = []
    for index, item in enumerate(raw):
        where = f"assessment[{index}]"
        if not isinstance(item, dict):
            raise SetupError(f"{where} must be an object")
        run_id = item.get("run_id")
        assessor = item.get("assessor")
        if not isinstance(run_id, str) or run_id not in valid_ids:
            raise SetupError(f"{where}.run_id is missing or does not name a planned run")
        if not isinstance(assessor, str) or not assessor.strip():
            raise SetupError(f"{where}.assessor must be a nonempty string")
        assessor = assessor.strip()
        key = (run_id, assessor)
        if key in seen:
            raise SetupError(f"Duplicate assessment for run_id={run_id!r}, assessor={assessor!r}")
        seen.add(key)
        nested_scores = item.get("scores", {})
        if not isinstance(nested_scores, dict):
            raise SetupError(f"{where}.scores must be an object when supplied")
        scores: Dict[str, float] = {}
        for criterion in CRITERIA:
            value = item[criterion] if criterion in item else nested_scores.get(criterion)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise SetupError(f"{where} criterion {criterion!r} must be numeric")
            if not math.isfinite(value) or not 1 <= float(value) <= 5:
                raise SetupError(f"{where} criterion {criterion!r} must be finite and in [1, 5]")
            scores[criterion] = float(value)
        notes = item.get("notes", "")
        if not isinstance(notes, str):
            raise SetupError(f"{where}.notes must be a string")
        normalized.append(
            {"run_id": run_id, "assessor": assessor.strip(), "scores": scores, "notes": notes}
        )
    return normalized


def decode_artifact_json(path: Path, label: str, warnings: List[str]) -> Optional[Any]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        warnings.append(f"Could not parse {label} {path}: {exc}")
        return None


def normalize_text_file(path: Path) -> None:
    try:
        data = path.read_bytes()
        path.write_text(data.decode("utf-8", errors="replace"), encoding="utf-8")
    except OSError:
        # The original capture remains available if normalization is not possible.
        pass


def relative_artifact(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def execute_one(
    planned: Mapping[str, Any],
    command_template: str,
    case_dir: Path,
    output_root: Path,
) -> Dict[str, Any]:
    run_dir = output_root / "runs" / planned["pair_id"] / f"slot-{planned['slot']}"
    artifact_dir = run_dir / "output"
    work_dir = run_dir / "work"
    run_dir.mkdir(parents=True, exist_ok=False)
    artifact_dir.mkdir()
    work_dir.mkdir()
    values = {
        "case_dir": str(case_dir),
        "output_dir": str(artifact_dir),
        "work_dir": str(work_dir),
        "run_dir": str(run_dir),
    }
    command = command_template.format_map(values)
    stdout_path = run_dir / "stdout.txt"
    stderr_path = run_dir / "stderr.txt"
    started_at = utc_now()
    start = time.perf_counter()
    exit_code: Optional[int] = None
    launch_error: Optional[str] = None
    try:
        with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
            completed = subprocess.run(
                command,
                shell=True,
                cwd=str(work_dir),
                stdout=stdout,
                stderr=stderr,
                check=False,
            )
        exit_code = completed.returncode
    except OSError as exc:
        launch_error = str(exc)
        with stderr_path.open("ab") as stderr:
            stderr.write(("Runner launch error: " + str(exc) + "\n").encode("utf-8", errors="replace"))
    wall_seconds = max(0.0, time.perf_counter() - start)
    normalize_text_file(stdout_path)
    normalize_text_file(stderr_path)

    warnings: List[str] = []
    result_path = artifact_dir / "result.json"
    usage_path = artifact_dir / "usage.json"
    result = decode_artifact_json(result_path, "result.json", warnings)
    usage = decode_artifact_json(usage_path, "usage.json", warnings)
    result_present = result_path.exists()
    result_valid = result is None and not result_present
    result_status: Optional[str] = None
    validation_passed: Optional[bool] = None

    if result_present and isinstance(result, dict):
        result_valid = True
        if "status" in result:
            if isinstance(result["status"], str):
                result_status = result["status"]
            else:
                warnings.append("result.json status is not a string")
                result_valid = False
        validation = result.get("validation")
        if isinstance(validation, dict) and "passed" in validation:
            if isinstance(validation["passed"], bool):
                validation_passed = validation["passed"]
            else:
                warnings.append("result.json validation.passed is not boolean")
    elif result_present:
        warnings.append("result.json must contain an object when present")

    usage_values: Dict[str, Optional[float]] = {field: None for field in USAGE_FIELDS}
    if usage is not None:
        if not isinstance(usage, dict):
            warnings.append("usage.json must contain an object when present")
        else:
            for field in USAGE_FIELDS:
                if field not in usage or usage[field] is None:
                    continue
                value = usage[field]
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    or value < 0
                ):
                    warnings.append(f"usage.json {field} must be a finite nonnegative number; ignored")
                    continue
                usage_values[field] = value

    status_is_success = result_status is None or result_status.lower() in SUCCESS_STATUSES
    if result_status is not None and not status_is_success:
        warnings.append(f"result.json status {result_status!r} is not a recognized success status")
    succeeded = (
        launch_error is None
        and exit_code == 0
        and result_valid
        and status_is_success
    )
    return {
        **planned,
        "case_id": None,  # Replaced by run_benchmark with the stable case ID.
        "command": command,
        "started_at": started_at,
        "finished_at": utc_now(),
        "wall_time_seconds": wall_seconds,
        "exit_code": exit_code,
        "execution_succeeded": succeeded,
        "stdout_path": relative_artifact(stdout_path, output_root),
        "stderr_path": relative_artifact(stderr_path, output_root),
        "output_dir": relative_artifact(artifact_dir, output_root),
        "work_dir": relative_artifact(work_dir, output_root),
        "result_json_present": result_present,
        "result_status": result_status,
        "validation_passed": validation_passed,
        "usage": usage_values,
        "warnings": warnings,
        "launch_error": launch_error,
    }


def numeric_stats(values: Sequence[float]) -> Dict[str, Optional[float]]:
    if not values:
        return {"mean": None, "sample_stdev": None, "min": None, "max": None}
    return {
        "mean": statistics.fmean(values),
        "sample_stdev": statistics.stdev(values) if len(values) > 1 else None,
        "min": min(values),
        "max": max(values),
    }


def aggregate_condition(
    condition: str,
    records: Sequence[Mapping[str, Any]],
    assessments: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    selected = [record for record in records if record["condition"] == condition]
    by_run: Dict[str, List[Mapping[str, Any]]] = {}
    for assessment in assessments:
        by_run.setdefault(assessment["run_id"], []).append(assessment)
    run_ids = {record["run_id"] for record in selected}
    selected_assessments = [a for a in assessments if a["run_id"] in run_ids]
    gate_passes = sum(record["validation_passed"] is True for record in selected)
    usage_summary: Dict[str, Any] = {}
    for field in USAGE_FIELDS:
        values = [record["usage"][field] for record in selected if record["usage"][field] is not None]
        usage_summary[field] = {
            "available_runs": len(values),
            "mean": statistics.fmean(values) if values else None,
            "total": sum(values) if values else None,
        }
    criteria_summary: Dict[str, Any] = {}
    for criterion in CRITERIA:
        values = [a["scores"][criterion] for a in selected_assessments]
        criteria_summary[criterion] = {
            "observations": len(values),
            **numeric_stats(values),
        }
    return {
        "runs": len(selected),
        "successes": sum(bool(record["execution_succeeded"]) for record in selected),
        "success_rate": (
            sum(bool(record["execution_succeeded"]) for record in selected) / len(selected)
            if selected
            else None
        ),
        "gate_pass_rate_process_metric_non_circular": gate_passes / len(selected) if selected else None,
        "gate_passes": gate_passes,
        "gate_missing_count": sum(record["validation_passed"] is None for record in selected),
        "wall_time_seconds": numeric_stats([record["wall_time_seconds"] for record in selected]),
        "usage": usage_summary,
        "blind_assessments": {
            "responses": len(selected_assessments),
            "runs_with_assessments": sum(run_id in by_run for run_id in run_ids),
            "criterion_means_and_variance": criteria_summary,
        },
    }


def make_pairs(
    records: Sequence[Mapping[str, Any]], assessments: Sequence[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    by_pair: Dict[int, Dict[str, Mapping[str, Any]]] = {}
    for record in records:
        by_pair.setdefault(record["repetition"], {})[record["condition"]] = record
    assessment_index = {(a["run_id"], a["assessor"]): a for a in assessments}
    pairs: List[Dict[str, Any]] = []
    for repetition in sorted(by_pair):
        baseline = by_pair[repetition]["baseline"]
        skill = by_pair[repetition]["skill"]
        baseline_assessors = {
            a["assessor"] for a in assessments if a["run_id"] == baseline["run_id"]
        }
        skill_assessors = {a["assessor"] for a in assessments if a["run_id"] == skill["run_id"]}
        blind_deltas: List[Dict[str, Any]] = []
        for assessor in sorted(baseline_assessors & skill_assessors):
            base_scores = assessment_index[(baseline["run_id"], assessor)]["scores"]
            skill_scores = assessment_index[(skill["run_id"], assessor)]["scores"]
            blind_deltas.append(
                {
                    "assessor": assessor,
                    "criterion_deltas_skill_minus_baseline": {
                        criterion: skill_scores[criterion] - base_scores[criterion]
                        for criterion in CRITERIA
                    },
                }
            )
        usage_deltas: Dict[str, Optional[float]] = {}
        for field in USAGE_FIELDS:
            base_value = baseline["usage"][field]
            skill_value = skill["usage"][field]
            usage_deltas[field] = (
                skill_value - base_value
                if base_value is not None and skill_value is not None
                else None
            )
        pairs.append(
            {
                "pair_id": baseline["pair_id"],
                "case_id": baseline["case_id"],
                "repetition": repetition,
                "baseline_run_id": baseline["run_id"],
                "skill_run_id": skill["run_id"],
                "execution_order": [
                    record["run_id"]
                    for record in sorted(
                        (baseline, skill), key=lambda item: item["started_at"]
                    )
                ],
                "both_execution_succeeded": bool(
                    baseline["execution_succeeded"] and skill["execution_succeeded"]
                ),
                "wall_time_delta_seconds_skill_minus_baseline": (
                    skill["wall_time_seconds"] - baseline["wall_time_seconds"]
                ),
                "usage_deltas_skill_minus_baseline": usage_deltas,
                "paired_blind_deltas": blind_deltas,
            }
        )
    return pairs


def scorecard_template(records: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "evidence_class": "template_only_not_assessment_evidence",
        "instructions": (
            "Give assessors only blinded artifacts and the criterion rubric, not benchmark.json, "
            "commands, logs, or condition labels. Duplicate an entry for each independent assessor; "
            "replace assessor and every null score, then supply this list as --blind-assessments. "
            "Scores use the protocol's 1-5 anchors. Empty/template entries are not evidence."
        ),
        "criteria": list(CRITERIA),
        "assessments": [
            {
                "run_id": record["run_id"],
                "assessor": "",
                "scores": {criterion: None for criterion in CRITERIA},
                "notes": "",
            }
            for record in records
        ],
    }


def ensure_output_location(case_dir: Path, output_root: Path) -> None:
    if output_root == case_dir or case_dir in output_root.parents:
        raise SetupError("--output must not be the case directory or one of its descendants")
    if output_root.exists():
        if not output_root.is_dir():
            raise SetupError("--output exists and is not a directory")
        if any(output_root.iterdir()):
            raise SetupError("--output must be absent or empty; refusing to reuse nonempty results")
    else:
        output_root.mkdir(parents=True)


def run_benchmark(
    case_dir_value: str,
    baseline_command: str,
    skill_command: str,
    repetitions: int,
    output_value: str,
    config_value: Optional[str],
    assessments_value: Optional[str],
) -> Tuple[Dict[str, Any], int]:
    case_dir = Path(case_dir_value).expanduser().resolve()
    if not case_dir.is_dir():
        raise SetupError(f"--case-dir is not a directory: {case_dir}")
    if repetitions < 1:
        raise SetupError("--runs must be at least 1")
    validate_command_template(baseline_command, "--baseline-command")
    validate_command_template(skill_command, "--skill-command")
    config = parse_config(config_value)
    output_root = Path(output_value).expanduser().resolve()
    plan = build_plan(repetitions)
    assessments: List[Dict[str, Any]] = []
    if assessments_value:
        assessment_path = Path(assessments_value).expanduser().resolve()
        raw_assessments = load_json_file(assessment_path, "blind assessments")
        assessments = normalize_assessments(raw_assessments, [p["run_id"] for p in plan])

    ensure_output_location(case_dir, output_root)
    case_id = case_dir.name
    records: List[Dict[str, Any]] = []
    for planned in plan:
        template = baseline_command if planned["condition"] == "baseline" else skill_command
        record = execute_one(planned, template, case_dir, output_root)
        record["case_id"] = case_id
        records.append(record)

    failures = [
        {
            "run_id": record["run_id"],
            "condition": record["condition"],
            "exit_code": record["exit_code"],
            "launch_error": record["launch_error"],
            "warnings": record["warnings"],
        }
        for record in records
        if not record["execution_succeeded"]
    ]
    conditions = {
        condition: aggregate_condition(condition, records, assessments)
        for condition in CONDITIONS
    }
    report: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "benchmark_type": "paired_no_skill_vs_skill",
        "evidence_class": "real_execution_process_evidence; semantic_quality_only_if_blind_assessments_supplied",
        "status": "completed_with_failures" if failures else "completed",
        "created_at": utc_now(),
        "case": {"case_id": case_id, "case_dir": str(case_dir)},
        "design": {
            "repetitions_per_condition": repetitions,
            "order_counterbalancing": (
                "Odd repetitions run baseline then Skill; even repetitions run Skill then baseline. "
                "Odd repetition counts leave one extra baseline-first pair."
            ),
            "separate_clean_run_directories": True,
            "run_ids_are_condition_opaque": True,
        },
        "config": config,
        "config_completeness": {
            key: isinstance(config, dict) and key in config
            for key in ("model", "version", "decoding", "tools", "budgets")
        },
        "commands": {"baseline": baseline_command, "skill": skill_command},
        "metric_interpretation": {
            "success": (
                "Exit code 0, no launch error, parseable result.json when present, and a recognized "
                "success status when status is present. A missing result.json does not by itself fail a run."
            ),
            "gate": (
                "validation.passed=true divided by all runs; missing/nonboolean values count as not passed. "
                "NON-CIRCULAR PROCESS METRIC ONLY: it is not semantic quality or an official score."
            ),
            "usage": "Means and totals use only runs with each field available; no zero imputation.",
            "blind_scores": (
                "Arithmetic means of supplied independent 1-5 assessments only. The runner computes no "
                "semantic score, composite score, or official quality claim."
            ),
        },
        "conditions": conditions,
        "runs": records,
        "pairs": make_pairs(records, assessments),
        "blind_assessments": assessments,
        "failures": failures,
    }
    write_json(output_root / "benchmark.json", report)
    if not assessments:
        write_json(output_root / "scorecard-template.json", scorecard_template(records))
    return report, (1 if failures else 0)


def aggregate_existing(benchmark_value: str, assessments_value: str) -> Dict[str, Any]:
    """Join locked assessments to the original runs without rerunning commands."""
    benchmark_path = Path(benchmark_value).expanduser().resolve()
    loaded = load_json_file(benchmark_path, "benchmark")
    if not isinstance(loaded, dict) or not isinstance(loaded.get("runs"), list):
        raise SetupError("--benchmark must contain a benchmark.json object with a runs list")
    records = loaded["runs"]
    run_ids: List[str] = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise SetupError(f"benchmark runs[{index}] must be an object")
        run_id = record.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            raise SetupError(f"benchmark runs[{index}] lacks a valid run_id")
        if record.get("condition") not in CONDITIONS:
            raise SetupError(f"benchmark runs[{index}] has an invalid condition")
        run_ids.append(run_id)
    if len(set(run_ids)) != len(run_ids):
        raise SetupError("benchmark run_id values must be unique")
    if not run_ids:
        raise SetupError("benchmark contains no runs")
    assessment_path = Path(assessments_value).expanduser().resolve()
    raw_assessments = load_json_file(assessment_path, "blind assessments")
    assessments = normalize_assessments(raw_assessments, run_ids)
    if not assessments:
        raise SetupError("aggregate requires at least one blind assessment")
    report = dict(loaded)
    try:
        report["conditions"] = {
            condition: aggregate_condition(condition, records, assessments)
            for condition in CONDITIONS
        }
        report["pairs"] = make_pairs(records, assessments)
    except (KeyError, TypeError, ValueError) as exc:
        raise SetupError(f"benchmark run records are incomplete or invalid: {exc}") from exc
    report["blind_assessments"] = assessments
    report["assessment_aggregation"] = {
        "aggregated_at": utc_now(),
        "external_commands_rerun": False,
        "source_benchmark": str(benchmark_path),
    }
    write_json(benchmark_path, report)
    return report


def quote_argument(value: str) -> str:
    return subprocess.list2cmdline([value]) if sys.platform == "win32" else shlex.join([value])


def synthetic_command(condition: str) -> str:
    child_code = (
        "import json,pathlib,sys,time;"
        "out=pathlib.Path(sys.argv[1]);condition=sys.argv[2];"
        "json.dump({'status':'success','validation':{'passed':True}},"
        "open(out/'result.json','w',encoding='utf-8'));"
        "json.dump({'model_requests':2 if condition=='baseline' else 1,"
        "'input_tokens':100 if condition=='baseline' else 80,"
        "'output_tokens':40 if condition=='baseline' else 30,"
        "'retries':0,'manual_corrections':0},"
        "open(out/'usage.json','w',encoding='utf-8'));"
        "print('synthetic harness: '+condition);time.sleep(0.005)"
    )
    child_code = child_code.replace("{", "{{").replace("}", "}}")
    return (
        f"{quote_argument(sys.executable)} -B -c {quote_argument(child_code)} "
        f'"{{output_dir}}" {condition}'
    )


@contextmanager
def workspace_scratch_directory() -> Iterator[Path]:
    """Create a collision-resistant local directory and remove it on exit."""
    root = Path.cwd() / f".benchmark-self-check-{uuid.uuid4().hex}"
    root.mkdir()
    try:
        yield root
    finally:
        shutil.rmtree(root)


def self_check() -> int:
    checks: List[str] = []

    def require(condition: bool, message: str) -> None:
        if not condition:
            raise AssertionError(message)
        checks.append(message)

    try:
        # Use explicit workspace scratch rather than a host-global temp directory.
        with workspace_scratch_directory() as root:
            case_dir = root / "case"
            case_dir.mkdir()
            (case_dir / "input.txt").write_text("synthetic input\n", encoding="utf-8")
            config = json.dumps(
                {
                    "model": "synthetic-local-process",
                    "version": "self-check-1",
                    "decoding": {},
                    "tools": [],
                    "budgets": {},
                }
            )
            first, first_code = run_benchmark(
                str(case_dir),
                synthetic_command("baseline"),
                synthetic_command("skill"),
                2,
                str(root / "without-assessments"),
                config,
                None,
            )
            require(first_code == 0 and first["status"] == "completed", "local processes succeed")
            require(len(first["runs"]) == 4 and len(first["pairs"]) == 2, "paired per-run records exist")
            require(
                first["runs"][0]["condition"] == "baseline"
                and first["runs"][1]["condition"] == "skill"
                and first["runs"][2]["condition"] == "skill"
                and first["runs"][3]["condition"] == "baseline",
                "condition order is counterbalanced",
            )
            require(
                all(Path(root / "without-assessments" / r["stdout_path"]).is_file() for r in first["runs"]),
                "stdout/stderr artifacts are captured as files",
            )
            require(
                first["conditions"]["baseline"]["usage"]["model_requests"]["mean"] == 2
                and first["conditions"]["skill"]["usage"]["model_requests"]["mean"] == 1,
                "available usage fields aggregate without imputation",
            )
            require(
                first["conditions"]["skill"]["gate_pass_rate_process_metric_non_circular"] == 1.0,
                "gate rate is captured as a process metric",
            )
            require((root / "without-assessments" / "scorecard-template.json").is_file(), "template is written without assessments")

            assessment_rows = []
            for record in first["runs"]:
                score = 2 if record["condition"] == "baseline" else 4
                assessment_rows.append(
                    {
                        "run_id": record["run_id"],
                        "assessor": "synthetic-assessor",
                        "scores": {criterion: score for criterion in CRITERIA},
                        "notes": "Synthetic arithmetic check only; not quality evidence.",
                    }
                )
            assessment_path = root / "assessments.json"
            write_json(assessment_path, assessment_rows)
            original_runs = first["runs"]
            aggregated = aggregate_existing(
                str(root / "without-assessments" / "benchmark.json"), str(assessment_path)
            )
            require(aggregated["runs"] == original_runs, "post-hoc aggregation preserves original runs")
            require(
                aggregated["assessment_aggregation"]["external_commands_rerun"] is False
                and aggregated["conditions"]["skill"]["blind_assessments"]["criterion_means_and_variance"]["fidelity"]["mean"] == 4,
                "post-hoc aggregation joins scores without rerunning commands",
            )
            second, second_code = run_benchmark(
                str(case_dir),
                synthetic_command("baseline"),
                synthetic_command("skill"),
                2,
                str(root / "with-assessments"),
                config,
                str(assessment_path),
            )
            require(second_code == 0, "assessed synthetic harness succeeds")
            require(
                second["conditions"]["baseline"]["blind_assessments"]["criterion_means_and_variance"]["fidelity"]["mean"] == 2
                and second["conditions"]["skill"]["blind_assessments"]["criterion_means_and_variance"]["fidelity"]["mean"] == 4,
                "blind criterion means use supplied scores only",
            )
            require(
                all(len(pair["paired_blind_deltas"]) == 1 for pair in second["pairs"]),
                "paired assessor deltas are retained",
            )
            require(not (root / "with-assessments" / "scorecard-template.json").exists(), "template is omitted with assessments")

            failure_command = (
                f"{quote_argument(sys.executable)} -B -c "
                f"{quote_argument('import sys;print(\"intentional synthetic failure\");sys.exit(7)')}"
            )
            failed, failure_code = run_benchmark(
                str(case_dir),
                failure_command,
                synthetic_command("skill"),
                1,
                str(root / "failure-propagation"),
                config,
                None,
            )
            failed_baseline = next(r for r in failed["runs"] if r["condition"] == "baseline")
            require(
                failure_code == 1 and failed_baseline["exit_code"] == 7,
                "child failure produces a nonzero runner result",
            )
            require(
                failed["conditions"]["baseline"]["success_rate"] == 0
                and failed["conditions"]["skill"]["success_rate"] == 1
                and len(failed["failures"]) == 1,
                "failure records and success rates retain the failed pair member",
            )
            require(
                not any(path.name == "__pycache__" for path in root.rglob("__pycache__")),
                "self-check leaves no bytecode cache",
            )
        emit(
            sys.stdout,
            {
                "status": "passed",
                "evidence_class": "synthetic_harness_test",
                "quality_interpretation": "Validates runner plumbing and arithmetic only; not actual quality-gain evidence.",
                "checks": checks,
            },
        )
        return 0
    except Exception as exc:
        emit(
            sys.stderr,
            {
                "status": "failed",
                "evidence_class": "synthetic_harness_test",
                "error_type": type(exc).__name__,
                "message": str(exc),
            },
        )
        return 1


def make_parser() -> argparse.ArgumentParser:
    parser = JSONArgumentParser(
        description=(
            "Run paired no-Skill vs Skill commands with clean directories, counterbalancing, "
            "process metrics, and optional independent blind assessments. No official quality score is computed."
        )
    )
    subparsers = parser.add_subparsers(dest="subcommand", required=True)
    run = subparsers.add_parser("run", help="execute a paired benchmark")
    run.add_argument("--case-dir", required=True, help="read-only benchmark case directory")
    run.add_argument("--baseline-command", required=True, help="no-Skill command template")
    run.add_argument("--skill-command", required=True, help="Skill command template")
    run.add_argument("--runs", type=int, default=3, help="paired repetitions per condition (default: 3)")
    run.add_argument("--output", required=True, help="absent or empty output directory")
    run.add_argument(
        "--config",
        help="inline JSON object, JSON file path, or @file recording model/version/decoding/tools/budgets",
    )
    run.add_argument("--blind-assessments", help="JSON list of independent run-level criterion assessments")
    run.epilog = (
        "Command placeholders: {case_dir}, {output_dir}, {work_dir}, {run_dir}. "
        "Commands may write output_dir/result.json and output_dir/usage.json."
    )
    aggregate = subparsers.add_parser(
        "aggregate", help="join locked blind assessments to an existing benchmark without rerunning commands"
    )
    aggregate.add_argument("--benchmark", required=True, help="existing benchmark.json to update")
    aggregate.add_argument("--blind-assessments", required=True, help="locked JSON assessment list")
    subparsers.add_parser(
        "self-check", help="run a reversible local synthetic harness (never quality-gain evidence)"
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)
    if args.subcommand == "self-check":
        return self_check()
    try:
        if args.subcommand == "aggregate":
            report = aggregate_existing(args.benchmark, args.blind_assessments)
            benchmark_path = Path(args.benchmark).expanduser().resolve()
            return_code = 1 if report.get("failures") else 0
        else:
            report, return_code = run_benchmark(
                args.case_dir,
                args.baseline_command,
                args.skill_command,
                args.runs,
                args.output,
                args.config,
                args.blind_assessments,
            )
            benchmark_path = Path(args.output).expanduser().resolve() / "benchmark.json"
    except SetupError as exc:
        emit(
            sys.stderr,
            {"status": "setup_failed", "error_type": "SetupError", "message": str(exc)},
        )
        return 2
    except OSError as exc:
        emit(
            sys.stderr,
            {"status": "setup_failed", "error_type": type(exc).__name__, "message": str(exc)},
        )
        return 2
    emit(
        sys.stdout,
        {
            "status": report["status"],
            "benchmark_json": str(benchmark_path),
            "scorecard_template": (
                str(benchmark_path.parent / "scorecard-template.json")
                if not report["blind_assessments"]
                else None
            ),
            "runs": len(report["runs"]),
            "failures": len(report["failures"]),
            "quality_claim": "none; blind criterion means are descriptive, not an official score",
        },
    )
    return return_code


if __name__ == "__main__":
    sys.exit(main())

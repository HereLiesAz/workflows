#!/usr/bin/env python3
"""Validate the one known CodeQL extractor-version diagnostic we temporarily tolerate."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ALLOWED_NOTIFICATION_ID = "java/extractor-agent/kotlin-version-too-new"


def _notifications(run: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for invocation in run.get("invocations", []):
        if isinstance(invocation, dict):
            found.extend(
                item for item in invocation.get("toolExecutionNotifications", [])
                if isinstance(item, dict)
            )
    found.extend(
        item for item in run.get("toolExecutionNotifications", [])
        if isinstance(item, dict)
    )
    return found


def _notification_id(notification: dict[str, Any]) -> str:
    descriptor = notification.get("descriptor")
    descriptor_id = descriptor.get("id") if isinstance(descriptor, dict) else None
    return str(descriptor_id or notification.get("ruleId") or notification.get("id") or "")


def validate_sarif_directory(directory: Path) -> list[str]:
    """Allow only the known Kotlin-version error; reject every other tool error."""
    if not directory.is_dir():
        raise ValueError(f"SARIF directory does not exist: {directory}")

    files = sorted(directory.glob("*.sarif"))
    if not files:
        raise ValueError(f"No SARIF files produced in {directory}")

    tolerated: list[str] = []
    unexpected: list[str] = []

    for path in files:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Cannot read SARIF file {path}: {exc}") from exc

        runs = document.get("runs")
        if not isinstance(runs, list):
            raise ValueError(f"SARIF file has no runs array: {path}")

        for run_index, run in enumerate(runs):
            if not isinstance(run, dict):
                continue
            for notification in _notifications(run):
                if notification.get("level") != "error":
                    continue

                notification_id = _notification_id(notification)
                message = notification.get("message")
                message_text = message.get("text") if isinstance(message, dict) else None
                detail = message_text or notification_id or "unidentified error notification"
                label = f"{path.name} run {run_index}: {detail}"

                if notification_id == ALLOWED_NOTIFICATION_ID:
                    tolerated.append(label)
                else:
                    unexpected.append(label)

    if unexpected:
        raise ValueError("Unexpected CodeQL error notification(s): " + "; ".join(unexpected))
    if not tolerated:
        raise ValueError(
            "CodeQL init/analyze failed, but the expected "
            f"{ALLOWED_NOTIFICATION_ID!r} diagnostic was not present; refusing to mask the failure."
        )

    return tolerated


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"Usage: {Path(argv[0]).name} SARIF_DIRECTORY", file=sys.stderr)
        return 2

    try:
        tolerated = validate_sarif_directory(Path(argv[1]))
    except ValueError as exc:
        print(f"::error::{exc}")
        return 1

    for detail in tolerated:
        print(
            "::warning::Kotlin analysis is incomplete: CodeQL 2.27.7 does not yet support "
            f"Kotlin 2.5.0 ({detail}). Only this exact extractor notification is tolerated."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

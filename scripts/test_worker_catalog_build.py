#!/usr/bin/env python3
"""Every Worker deploy must compile the direct-dispatch catalog, and a failure must not block it."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def config() -> dict:
    text = re.sub(r"^\s*//.*$", "", (ROOT / "wrangler.jsonc").read_text(), flags=re.M)
    return json.loads(text)


def test_deploy_builds_the_catalog():
    command = config()["build"]["command"]
    assert "scripts/generate_event_consumers.py --routing --direct" in command
    assert "ruamel.yaml==" in command


def test_generation_failure_falls_back_to_the_checked_in_map():
    command = config()["build"]["command"]
    assert command.startswith("(") and ") || echo " in command


def test_generator_is_present():
    assert (ROOT / "scripts" / "generate_event_consumers.py").is_file()


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("worker catalog build ok")

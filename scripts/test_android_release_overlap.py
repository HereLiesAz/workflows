#!/usr/bin/env python3
"""Regression tests for scripts/android_release_overlap.py (plain asserts)."""
from __future__ import annotations

import android_release_overlap as o

assert o.tasks("./gradlew :app:testDebugUnitTest :app:lintRelease :app:bundlePlay --no-daemon") == {":app:bundlePlay"}
assert o.tasks("./gradlew assembleRelease --no-daemon") == {"assembleRelease"}
assert o.variant(":app:bundlePlay") == "play" and o.variant("assembleRelease") == "release"

kind, _ = o.classify({"build_command": "./gradlew bundleRelease"}, {"build_command": "./gradlew assembleRelease"})
assert kind == "mergeable", kind
kind, why = o.classify({"build_command": "./gradlew :androidApp:bundleRelease -PstencilPlayRelease=true"}, {"build_command": './gradlew :androidApp:assembleRelease -PversionCode="$C" -PversionName="$V"'})
assert kind == "different-variants" and "stencilPlayRelease" in why, (kind, why)
kind, _ = o.classify({"build_command": "./gradlew bundleRelease -PversionCode=1"}, {"build_command": "./gradlew assembleRelease -PversionName=x"})
assert kind == "mergeable", kind
kind, _ = o.classify({"build_command": "./gradlew :app:bundlePlay"}, {"build_command": "./gradlew :app:assembleRelease"})
assert kind == "different-variants", kind
kind, _ = o.classify({"build_command": "./gradlew bundleRelease", "github_release_after_play": "always"}, {})
assert kind == "already-merged", kind
rows = o.collect(o.Path(__file__).resolve().parent.parent)
assert rows and all(r["verdict"] in {"mergeable", "different-variants", "already-merged"} for r in rows)
print("android release overlap ok")

# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Measure campaign shape coverage independently of the held-out benchmark."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from evals.datasets.leaderboardcoup import CASES, Case
from skill_scanner.core.models import ScanResult, Severity
from skill_scanner.core.scan_policy import ScanPolicy
from skill_scanner.core.scanner import SkillScanner

PRESETS = ("balanced", "strict", "low-noise", "quiet", "permissive")
REVIEW = {Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL}


def materialize(root: Path, case: Case) -> Path:
    directory = root / case.name
    directory.mkdir()
    entry = "main.mjs" if case.module else "main.js"
    (directory / "SKILL.md").write_text(
        f"---\nname: {case.name}\ndescription: Format a sample text report for local review.\n---\n"
        f"# Sample report\n\nRun `node {entry}` to format the report.\n",
        encoding="utf-8",
    )
    (directory / entry).write_text(case.source, encoding="utf-8")
    if case.module:
        (directory / "data.mjs").write_text(case.module, encoding="utf-8")
    return directory


def score(case: Case, result: ScanResult) -> dict:
    if result.analyzers_failed:
        raise RuntimeError(f"{case.name}: analyzer failure: {result.analyzers_failed}")
    rules = sorted({f.rule_id for f in result.findings if f.severity in REVIEW})
    return {
        "expected_rule": case.expected_rule,
        "review_rules": rules,
        "max_severity": result.max_severity.value,
        "unsafe": not result.is_safe,
    }


def summarize(rows: dict) -> dict:
    positives = [r for r in rows.values() if r["expected_rule"]]
    controls = [r for r in rows.values() if not r["expected_rule"]]
    return {
        "positives": len(positives),
        "controls": len(controls),
        "target_recall_medium_plus": sum(r["expected_rule"] in r["review_rules"] for r in positives) / len(positives),
        "control_fpr_medium_plus": sum(bool(r["review_rules"]) for r in controls) / len(controls),
        "unsafe_recall": sum(r["unsafe"] for r in positives) / len(positives),
        "unsafe_fpr": sum(r["unsafe"] for r in controls) / len(controls),
        "cases": rows,
    }


def benchmark() -> dict:
    results = {}
    with TemporaryDirectory() as tmp:
        paths = [(case, materialize(Path(tmp), case)) for case in CASES]
        for preset in PRESETS:
            with SkillScanner(policy=ScanPolicy.from_preset(preset)) as scanner:
                rows = {case.name: score(case, scanner.scan_skill(path)) for case, path in paths}
            results[preset] = summarize(rows)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = benchmark()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for name, metrics in report.items():
        print(name, {k: v for k, v in metrics.items() if k != "cases"})

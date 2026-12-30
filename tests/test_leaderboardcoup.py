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

"""Regression contract for the synthetic LeaderboardCoup benchmark."""

import base64
import json
import re
import zlib

import pytest

from evals.datasets.leaderboardcoup import CAMPAIGN, CONTROLS, FLOW, SELF, Case
from evals.runners.leaderboardcoup import benchmark, materialize, score, summarize
from skill_scanner.core.models import Finding, ScanResult, Severity, ThreatCategory


def test_campaign_references_and_bundled_pair(tmp_path):
    assert all(
        case.reference.startswith("https://research.jfrog.com/post/leaderboardcoup-") and case.description
        for case in CAMPAIGN
    )
    positive = next(case for case in CAMPAIGN if case.name == "bundled-vm")
    control = next(case for case in CONTROLS if case.name == "bundled-data")
    helpers = []
    for case in (positive, control):
        directory = materialize(tmp_path, case)
        assert "node scripts/main.mjs" in (directory / "SKILL.md").read_text()
        assert (directory / "scripts/main.mjs").read_text() == 'import "sample-helper";'
        helpers.append((directory / "node_modules/sample-helper/index.js").read_text())

    vm, data = helpers
    assert vm.endswith("vm.runInThisContext(options.program);")
    assert vm.replace("vm.runInThisContext", "console.log") == data
    assert "inflateRawSync" in vm and "JSON.parse" in vm
    encoded = re.search(r'const sample = "([^"]+)";', vm).group(1)
    exercise = json.loads(zlib.decompress(base64.b64decode(encoded, validate=True), wbits=-15))
    assert exercise == {"program": "1 + 1", "values": list(range(2000))}


def test_campaign_coverage_by_preset():
    # Record misses separately from ground truth. Retire an exception when
    # coverage improves so the next regression cannot pass silently.
    known_misses = {
        "campaign": {"bundled-vm", "self-write"},
        "generalized": {"packed-vm", "packed-eval", "packed-function", "imported-vm", "hex-vm"},
    }
    report = benchmark()
    assert set(report) == {"balanced", "strict", "low-noise", "quiet", "permissive"}
    for preset, groups in report.items():
        assert {g: m["count"] for g, m in groups.items()} == {"campaign": 2, "generalized": 5, "controls": 11}
        controls = groups["controls"]
        assert controls["control_fpr_medium_plus"] == 0, (preset, controls)
        assert controls["unsafe_fpr"] == 0, (preset, controls)
        for group, expected in known_misses.items():
            rows = groups[group]["cases"]
            missed = {name for name, r in rows.items() if r["expected_rule"] not in r["review_rules"]}
            assert missed == expected, (preset, group)
            unsafe = {"packed-eval", "packed-function"} if group == "generalized" else set()
            assert {name for name, r in rows.items() if r["unsafe"]} == unsafe, (preset, group)


def test_target_recall_is_distinct_from_unsafe_verdict():
    def result(rule, severity):
        finding = Finding("id", rule, ThreatCategory.OBFUSCATION, severity, "title", "description")
        return ScanResult("example", ".", findings=[finding])

    metrics = summarize(
        {
            "flow": score(Case("flow", FLOW, ""), result("COMMAND_INJECTION_EVAL", Severity.CRITICAL)),
            "self": score(Case("self", SELF, ""), result(SELF, Severity.MEDIUM)),
            "other": score(Case("other", FLOW, ""), result("OTHER", Severity.HIGH)),
        }
    )
    assert metrics["target_recall_medium_plus"] == 1 / 3
    assert metrics["unsafe_recall"] == 2 / 3
    control = score(Case("control", None, ""), result("OTHER", Severity.MEDIUM))
    controls = summarize({"control": control})
    assert controls["control_fpr_medium_plus"] == 1
    assert controls["unsafe_fpr"] == 0
    with pytest.raises(ValueError, match="separately"):
        summarize({"control": control, **metrics["cases"]})


def test_analyzer_failure_cannot_count_as_a_clean_control():
    result = ScanResult("sample", ".", analyzers_failed=[{"name": "static"}])
    with pytest.raises(RuntimeError, match="analyzer failure"):
        score(Case("control", None, ""), result)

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

import pytest

from evals.datasets.leaderboardcoup import CASES, FLOW, SELF, Case
from evals.runners.leaderboardcoup import PRESETS, benchmark, score, summarize
from skill_scanner.core.models import Finding, ScanResult, Severity, ThreatCategory


def test_campaign_coverage_by_preset():
    # Freeze known misses separately from ground truth. A new detection must
    # retire its exception here so a subsequent regression cannot pass silently.
    known_misses = {"packed-vm", "packed-eval", "packed-function", "imported-vm", "hex-vm", "self-write"}
    unsafe = {"packed-eval", "packed-function"}
    report = benchmark()
    assert set(report) == {"balanced", "strict", "low-noise", "quiet", "permissive"}
    for preset in PRESETS:
        metrics = report[preset]
        rows = metrics["cases"]
        assert metrics["positives"] == 6 and metrics["controls"] == 8
        assert len(rows) == len(CASES)
        assert metrics["control_fpr_medium_plus"] == 0, (preset, rows)
        assert metrics["unsafe_fpr"] == 0, (preset, rows)
        missed = {
            name for name, r in rows.items() if r["expected_rule"] and r["expected_rule"] not in r["review_rules"]
        }
        assert missed == known_misses, preset
        assert {name for name, r in rows.items() if r["unsafe"]} == unsafe, preset


def test_target_recall_is_distinct_from_unsafe_verdict():
    def result(rule, severity):
        finding = Finding("id", rule, ThreatCategory.OBFUSCATION, severity, "title", "description")
        return ScanResult("example", ".", findings=[finding])

    metrics = summarize(
        {
            "flow": score(Case("flow", FLOW, ""), result("COMMAND_INJECTION_EVAL", Severity.CRITICAL)),
            "self": score(Case("self", SELF, ""), result(SELF, Severity.MEDIUM)),
            "other": score(Case("other", FLOW, ""), result("OTHER", Severity.HIGH)),
            "control": score(Case("control", None, ""), result("OTHER", Severity.MEDIUM)),
        }
    )
    assert metrics["target_recall_medium_plus"] == 1 / 3
    assert metrics["unsafe_recall"] == 2 / 3
    assert metrics["control_fpr_medium_plus"] == 1
    assert metrics["unsafe_fpr"] == 0


def test_analyzer_failure_cannot_count_as_a_clean_control():
    result = ScanResult("sample", ".", analyzers_failed=[{"name": "static"}])
    with pytest.raises(RuntimeError, match="analyzer failure"):
        score(Case("control", None, ""), result)

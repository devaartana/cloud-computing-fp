"""Offline tests for the autoscaling demo. Never contact a real deployment."""

import csv
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree

import demo_scale as demo
import scale_report as report


def deployment(rule=None, count=1):
    return dict(name="saas", database="saas-db", url="http://demo.invalid", release=2,
                replicas=[dict(status="running", host="private-host")] * count, autoscale=rule)


class DemoTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.cli = self.mock("demo_scale.paas")
        self.get = self.mock("demo_scale.get")
        self.mock_env = patch.dict(os.environ, EVIDENCE_DIR=folder.name, COOLDOWN_SECONDS="180")
        self.mock_env.start()
        self.addCleanup(self.mock_env.stop)

    def mock(self, target, **options):
        p = patch(target, **options)
        self.addCleanup(p.stop)
        return p.start()

    def test_wrong_target_policy_or_replica_stops_before_load(self):
        for change in [dict(database="other"), dict(name="other"), dict(replicas=[]),
                       dict(autoscale=dict(demo.RULE, max=4)), dict(url="http://demo.invalid/path")]:
            with self.subTest(change=change):
                self.cli.reset_mock()
                self.cli.return_value = json.dumps({**deployment(), **change})
                with self.assertRaises(ValueError):
                    demo.run("report", self.folder, lambda msg: None)
                self.cli.assert_called_once_with("info", "saas", "--json")
                self.get.assert_not_called()

    def test_status_does_not_send_traffic_or_change_policy(self):
        self.cli.side_effect = [json.dumps(deployment()), ",".join(report.HEADER)]
        demo.run("status", self.folder, lambda msg: None)
        self.assertEqual([c.args for c in self.cli.call_args_list],
                         [("info", "saas", "--json"), ("metrics", "saas")])
        self.get.assert_not_called()
        self.assertEqual(json.loads((self.folder / "status.json").read_text())["recentSamples"], 0)

    def test_interruption_restores_original_replica_count(self):
        self.mock("demo_scale.smoke")
        self.mock("demo_scale.measure", side_effect=KeyboardInterrupt)
        self.mock("demo_scale.info", side_effect=[
            deployment(count=2), deployment(demo.RULE, 2), deployment(demo.RULE, 3),
            deployment(count=3), deployment(count=2),
        ])
        with self.assertRaises(KeyboardInterrupt):
            demo.run("report", self.folder, lambda msg: None)
        self.assertEqual([c.args for c in self.cli.call_args_list], [
            ("autoscale", "saas", "--min", "1", "--max", "3", "--rps", "20"),
            ("autoscale", "saas", "--off"), ("scale", "saas", "2"),
        ])

    def test_conflicting_change_is_not_overwritten(self):
        for change in [dict(release=3), dict(autoscale=dict(demo.RULE, rps=10))]:
            self.cli.return_value = json.dumps({**deployment(demo.RULE), **change})
            with self.assertRaises(ValueError):
                demo.restore(deployment(), lambda msg: None)
        self.assertTrue(all(c.args[0] == "info" for c in self.cli.call_args_list))

    def test_smoke_rejects_an_unready_service(self):
        self.get.side_effect = [(200, b'{"status":"ok"}', {"Cache-Control": "no-store"}), (503, b"", {})]
        with self.assertRaisesRegex(ValueError, "ready=1 returned 503"):
            demo.smoke("http://demo.invalid", print)

    def test_request_slots_over_the_limit_are_skipped(self):
        clock = self.mock("demo_scale.time")
        clock.monotonic.return_value = 0
        pool = self.mock("demo_scale.ThreadPoolExecutor").return_value.__enter__.return_value
        # Workers stay busy until the scheduler drains their results at the end.
        pool.submit.side_effect = [
            Mock(**{"done.return_value": False, "result.return_value": ("now", 200, 1, 1)})
            for _ in range(8)
        ]
        stats = demo.traffic("http://demo.invalid", 10, 1, csv.writer(io.StringIO()))
        self.assertEqual(stats, dict(planned=10, ok=8, failed=0, skipped=2))

    def test_traffic_counts_invalid_pages_and_http_errors(self):
        self.get.side_effect = [(200, b"Sign in", {}), (200, b"wrong", {}), (503, b"", {}), (0, b"", {})]
        output = io.StringIO()
        stats = demo.traffic("http://demo.invalid", 4, 1, csv.writer(output))
        self.assertEqual(stats, dict(planned=4, ok=1, failed=3, skipped=0))
        self.assertIn(",503,", output.getvalue())
        self.assertTrue(all(call.args[1] == "/login" for call in self.get.call_args_list))

    def test_profiles_with_simulated_clock_and_paas(self):
        self.mock("demo_scale.smoke")
        clock = self.mock("demo_scale.time")
        clock.time.side_effect = clock.monotonic.side_effect = lambda: self.now
        clock.sleep.side_effect = lambda delay: setattr(self, "now", self.now + delay)
        self.mock("demo_scale.sys.stdin.isatty", return_value=True)
        prompt = self.mock("builtins.input")

        def fake_load(origin, rate, duration, writer):
            self.now += duration
            self.phases.append((rate, duration))
            return dict(ok=rate * duration, failed=0, skipped=0, planned=rate * duration)

        self.mock("demo_scale.traffic", side_effect=fake_load)

        def fake_cli(command, *args):
            if command == "info":
                return json.dumps(deployment(demo.RULE))
            if command == "hosts":
                return "host ready 768 512 -"
            if command == "metrics":
                lines = [",".join(report.HEADER)]
                for t in range(10, int(self.now) + 1, 10):
                    values = "48,3,4" if 31 < t < self.end else "0,1,3"
                    lines.append(f"{report.utc(t)},{values}")
                return "\n".join(lines)
            if command == "events":
                if args[1] == "-":
                    return ""
                return (f"{report.utc(40)} saas autoscaler: 48 req/s -> 3\n"
                        f"{report.utc(self.end + 30)} saas autoscaler: low -> 1")
            self.fail(f"Unexpected change to the active policy: {command}")

        self.cli.side_effect = fake_cli
        for mode, expected in [("--run", [(30, 60), (50, 120)]), ("--live", [(50, 60)])]:
            self.phases = []
            self.now = 1
            self.end = 31 + sum(duration for _, duration in expected)
            output = io.StringIO()
            with patch.object(sys, "argv", ["demo_scale.py", mode]), redirect_stdout(output):
                self.assertEqual(demo.main(), 0, output.getvalue())
            self.assertEqual(self.phases, expected)
            self.assertIn("Result PASS", output.getvalue())
            self.assertNotIn("private-host", output.getvalue())
        prompt.assert_called_once()
        for folder in self.folder.iterdir():
            self.assertIn("1 → 3 → 1", (folder / "laporan.md").read_text())
            self.assertIn("Router RPS", (folder / "scaling.svg").read_text())
            ElementTree.parse(folder / "scaling.svg")
            self.assertEqual(json.loads((folder / "hasil.json").read_text())["status"], "PASS")
            for file in folder.iterdir():
                self.assertNotIn("demo.invalid", file.read_text())
                self.assertNotIn("private-host", file.read_text())


class EvidenceTests(unittest.TestCase):
    rows = [report.Sample(t, rps, n, h) for t, rps, n, h in [
        (0, 0, 1, 3), (10, 0, 1, 3), (20, 0, 1, 3), (30, 30, 2, 3),
        (40, 50, 3, 4), (50, 8, 3, 4), (60, 0, 1, 3), (70, 0, 1, 3),
    ]]
    decisions = [(35, "target 3"), (60, "target 1")]

    def test_metrics_window_and_baseline(self):
        text = ",".join(report.HEADER) + "\n" + "\n".join(
            f"{report.utc(r.time)},{r.rps},{r.replicas},{r.hosts}" for r in self.rows)
        rows = report.samples(text, 0, 20)
        self.assertEqual(rows, self.rows[:3])
        self.assertTrue(demo.baseline_ready(rows, 21))
        self.assertFalse(demo.baseline_ready(rows, 55))
        self.assertFalse(demo.baseline_ready(self.rows[:4], 31))
        with self.assertRaises(ValueError):
            report.samples("wrong", 0, 100)
        with self.assertRaises(ValueError):
            report.assess(rows, 25, 50, 75, [], 1)

    def test_flat_hosts_and_incomplete_evidence(self):
        flat = [r._replace(hosts=3) for r in self.rows]
        m = report.assess(flat, 25, 50, 75, self.decisions, 1)["assessment"]
        self.assertTrue(m["autoVerified"])
        self.assertFalse(m["hostsScaled"])
        for rows, until, decisions, ok in [
            (self.rows, 75, [], 1), (self.rows, 150, self.decisions, 1),
            (self.rows, 75, self.decisions, 0),
            ([r._replace(rps=min(r.rps, 40)) for r in self.rows], 75, self.decisions, 1),
            (self.rows[:-1], 75, self.decisions, 1),
        ]:
            self.assertFalse(report.assess(rows, 25, 50, until, decisions, ok)["assessment"]["complete"])


if __name__ == "__main__":
    unittest.main()

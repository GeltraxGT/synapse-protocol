"""Tests for bin/synapse, bench/bench.py, and the Slice B documents.

Core presence is simulated, never assumed: the Slice A core may or may
not be merged into the checkout running these tests, so absent-core and
present-core paths are both exercised in a temporary copy of bin/ +
bench/ (with a clearly-labelled stub core for the present case). The
stub exists only inside the temp dir; no numbers from it are ever
written into the repository.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(REPO_ROOT, "bin", "synapse")
BENCH = os.path.join(REPO_ROOT, "bench", "bench.py")

STUB_CORE = '''
"""Test stub for synapse.core -- deterministic, conservation-respecting.

Exists only in a temp dir during tests. Not the real simulation.
"""

def run_simulation(policy, scenario, seed=42):
    offered = 100 + (seed % 5)
    rejected = 3 if scenario == "hostile_results" else 0
    return {
        "policy": policy,
        "scenario": scenario,
        "seed": seed,
        "calls_offered": offered,
        "calls_completed": offered - rejected,
        "calls_rejected": rejected,
        "bytes_total": offered * 64,
        "bytes_per_call": 64.0,
        "round_trips": 10,
        "latency_ticks_mean": 2.5,
        "latency_ticks_p95": 5.0,
        "partial_results": 20 if scenario == "streaming" else 0,
        "security_checks": offered,
        "injection_payloads_blocked": rejected,
        "injection_payloads_passed": 0,
    }
'''

BROKEN_CONSERVATION_CORE = '''
def run_simulation(policy, scenario, seed=42):
    return {"policy": policy, "scenario": scenario,
            "calls_offered": 10, "calls_completed": 10,
            "calls_rejected": 5}
'''

RAISING_CORE = '''
def run_simulation(policy, scenario, seed=42):
    raise RuntimeError("stub core exploded")
'''


def run_cli(args, cwd=REPO_ROOT, cli=CLI):
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [cli] + args, cwd=cwd, env=env,
        capture_output=True, text=True, timeout=60,
    )


class TempCheckout:
    """bin/ + bench/ copied to a temp dir, optionally with a stub core."""

    def __init__(self, core_source=None):
        self.dir = tempfile.mkdtemp(prefix="synapse-cli-test-")
        os.makedirs(os.path.join(self.dir, "bin"))
        os.makedirs(os.path.join(self.dir, "bench"))
        self.cli = os.path.join(self.dir, "bin", "synapse")
        shutil.copy2(CLI, self.cli)
        shutil.copy2(BENCH, os.path.join(self.dir, "bench", "bench.py"))
        if core_source is not None:
            pkg = os.path.join(self.dir, "synapse")
            os.makedirs(pkg)
            with open(os.path.join(pkg, "__init__.py"), "w") as fh:
                fh.write("")
            with open(os.path.join(pkg, "core.py"), "w") as fh:
                fh.write(core_source)

    def run(self, args):
        return run_cli(args, cwd=self.dir, cli=self.cli)

    def results_path(self):
        return os.path.join(self.dir, "bench", "results.json")

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class TestCliUsage(unittest.TestCase):
    def test_cli_is_executable(self):
        mode = os.stat(CLI).st_mode
        self.assertTrue(mode & stat.S_IXUSR, "bin/synapse must be executable")
        with open(CLI, "rb") as fh:
            self.assertTrue(fh.readline().startswith(b"#!"))

    def test_help_exit_0(self):
        for args in (["help"], ["--help"], ["-h"]):
            proc = run_cli(args)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("demo", proc.stdout)
            self.assertIn("bench", proc.stdout)
            self.assertIn("sim", proc.stdout)
            self.assertIn("modelled", proc.stdout)

    def test_no_args_exit_2(self):
        proc = run_cli([])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("usage", proc.stderr.lower())

    def test_unknown_command_exit_2(self):
        proc = run_cli(["frobnicate"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown command", proc.stderr)

    def test_sim_bad_policy_exit_2(self):
        proc = run_cli(["sim", "--policy", "carrier_pigeon"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown policy", proc.stderr)

    def test_sim_bad_scenario_exit_2(self):
        proc = run_cli(["sim", "--scenario", "lunch"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("unknown scenario", proc.stderr)

    def test_sim_bad_seed_exit_2(self):
        proc = run_cli(["sim", "--seed", "banana"])
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not an integer", proc.stderr)

    def test_sim_unknown_arg_exit_2(self):
        proc = run_cli(["sim", "--warp-drive"])
        self.assertEqual(proc.returncode, 2)

    def test_demo_unexpected_args_exit_2(self):
        proc = run_cli(["demo", "extra"])
        self.assertEqual(proc.returncode, 2)

    def test_bench_help_exit_0(self):
        proc = run_cli(["bench", "--help"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("results.json", proc.stdout)

    def test_bench_bad_scenario_exit_2(self):
        proc = run_cli(["bench", "--scenarios", "lunch"])
        self.assertEqual(proc.returncode, 2)


class TestAbsentCore(unittest.TestCase):
    """Core absent: refuse with exit 2, fabricate nothing."""

    def setUp(self):
        self.checkout = TempCheckout(core_source=None)

    def tearDown(self):
        self.checkout.cleanup()

    def test_demo_refuses_exit_2(self):
        proc = self.checkout.run(["demo"])
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("core simulation absent", proc.stderr)
        self.assertIn("fabricate", proc.stderr)

    def test_sim_refuses_exit_2(self):
        proc = self.checkout.run(
            ["sim", "--policy", "synapse", "--scenario", "small_calls"])
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("core simulation absent", proc.stderr)

    def test_bench_refuses_exit_2_and_writes_nothing(self):
        proc = self.checkout.run(["bench"])
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("core simulation absent", proc.stderr)
        self.assertFalse(
            os.path.exists(self.checkout.results_path()),
            "bench must not write results.json when the core is absent",
        )

    def test_bench_script_directly_refuses_exit_2(self):
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        proc = subprocess.run(
            [sys.executable,
             os.path.join(self.checkout.dir, "bench", "bench.py")],
            cwd=self.checkout.dir, env=env,
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertFalse(os.path.exists(self.checkout.results_path()))


class TestPresentCoreStub(unittest.TestCase):
    """Core present (temp stub): demo/bench/sim succeed with real passthrough."""

    def setUp(self):
        self.checkout = TempCheckout(core_source=STUB_CORE)

    def tearDown(self):
        self.checkout.cleanup()

    def test_demo_exit_0_labelled_modelled(self):
        proc = self.checkout.run(["demo"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("modelled", proc.stdout)
        self.assertIn("NOT a measurement of any real MCP", proc.stdout)
        self.assertIn("synapse", proc.stdout)
        self.assertIn("mcp_model", proc.stdout)
        self.assertIn("hostile_results", proc.stdout)

    def test_sim_exit_0_json_with_disclaimer(self):
        proc = self.checkout.run(
            ["sim", "--policy", "mcp_model", "--scenario", "streaming",
             "--seed", "7"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["modelled_baseline"])
        self.assertIn("modelled", payload["disclaimer"])
        self.assertEqual(payload["policy"], "mcp_model")
        self.assertEqual(payload["scenario"], "streaming")
        self.assertEqual(payload["seed"], 7)
        result = payload["result"]
        self.assertEqual(
            result["calls_completed"] + result["calls_rejected"],
            result["calls_offered"],
        )

    def test_sim_defaults(self):
        proc = self.checkout.run(["sim"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["policy"], "synapse")
        self.assertEqual(payload["scenario"], "small_calls")
        self.assertEqual(payload["seed"], 42)

    def test_bench_writes_results_json(self):
        proc = self.checkout.run(["bench", "--seeds", "42,7"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("modelled", proc.stdout)
        with open(self.checkout.results_path()) as fh:
            payload = json.load(fh)
        self.assertTrue(payload["modelled_baseline"])
        self.assertIn("NOT a measurement of any real MCP",
                      payload["disclaimer"])
        self.assertEqual(payload["policies"], ["synapse", "mcp_model"])
        self.assertEqual(len(payload["scenarios"]), 5)
        self.assertEqual(payload["seeds"], [42, 7])
        # 2 policies x 5 scenarios x 2 seeds, each passed through verbatim.
        self.assertEqual(len(payload["runs"]), 20)
        for run in payload["runs"]:
            result = run["result"]
            self.assertEqual(result["policy"], run["policy"])
            self.assertEqual(result["scenario"], run["scenario"])
            self.assertEqual(result["seed"], run["seed"])
            self.assertEqual(
                result["calls_completed"] + result["calls_rejected"],
                result["calls_offered"],
            )
        # Summary aggregates are computed from the runs (stub: 64.0).
        self.assertEqual(len(payload["summary"]), 10)
        for entry in payload["summary"]:
            self.assertEqual(entry["bytes_per_call_mean"], 64.0)
            self.assertEqual(entry["seeds"], 2)

    def test_bench_subset_selection(self):
        proc = self.checkout.run(
            ["bench", "--policies", "synapse",
             "--scenarios", "small_calls,streaming", "--seeds", "42"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(self.checkout.results_path()) as fh:
            payload = json.load(fh)
        self.assertEqual(len(payload["runs"]), 2)


class TestBrokenCore(unittest.TestCase):
    def test_conservation_violation_exit_1_no_file(self):
        checkout = TempCheckout(core_source=BROKEN_CONSERVATION_CORE)
        try:
            proc = checkout.run(["bench"])
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("conservation", proc.stderr)
            self.assertFalse(os.path.exists(checkout.results_path()))
            proc = checkout.run(["sim"])
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        finally:
            checkout.cleanup()

    def test_raising_core_exit_1(self):
        checkout = TempCheckout(core_source=RAISING_CORE)
        try:
            for args in (["demo"], ["sim"], ["bench"]):
                proc = checkout.run(args)
                self.assertEqual(proc.returncode, 1,
                                 f"{args}: {proc.stdout} {proc.stderr}")
            self.assertFalse(os.path.exists(checkout.results_path()))
        finally:
            checkout.cleanup()


class TestDocuments(unittest.TestCase):
    def read_doc(self, name):
        path = os.path.join(REPO_ROOT, name)
        self.assertTrue(os.path.isfile(path), f"{name} missing")
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def test_spec(self):
        text = self.read_doc("SPEC.md")
        low = text.lower()
        self.assertIn("not an ietf", low)
        for topic in ("framing", "handshake", "schema negotiation",
                      "capability token", "streaming", "multiplex",
                      "credit", "backpressure", "signed", "manifest",
                      "attestation", "error", "versioning",
                      "measurement", "hmac", "debuggability", "modelled"):
            self.assertIn(topic, low, f"SPEC.md missing topic: {topic}")
        for frame in ("HELLO", "HELLO_ACK", "CALL", "RESULT_CHUNK",
                      "RESULT_END", "ERROR", "CREDIT", "CANCEL", "MANIFEST"):
            self.assertIn(frame, text, f"SPEC.md missing frame: {frame}")

    def test_threat_model(self):
        text = self.read_doc("THREAT_MODEL.md")
        low = text.lower()
        for topic in ("prompt injection", "confused deputy",
                      "token theft", "replay", "manifest tampering",
                      "attestation forgery", "resource exhaustion",
                      "does not solve", "modelled"):
            self.assertIn(topic, low,
                          f"THREAT_MODEL.md missing topic: {topic}")

    def test_why_not_yet(self):
        text = self.read_doc("WHY_NOT_YET.md")
        low = text.lower()
        for topic in ("ecosystem", "network effect", "installed base",
                      "debuggability", "migration", "years",
                      "standardisation", "modelled"):
            self.assertIn(topic, low,
                          f"WHY_NOT_YET.md missing topic: {topic}")


if __name__ == "__main__":
    unittest.main()

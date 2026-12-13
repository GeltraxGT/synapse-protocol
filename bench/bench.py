#!/usr/bin/env python3
"""Benchmark runner for the Synapse Protocol simulation.

Runs the core simulation (``synapse.core.run_simulation``, Slice A) over
policies x scenarios x seeds and writes ``bench/results.json``.

Honesty rules (SPEC.md section 14):
  * ``mcp_model`` is a *modelled* MCP-style JSON-RPC baseline, not a
    measurement of any real MCP implementation. That disclaimer is
    embedded in results.json and printed with every summary.
  * If the core is absent, this script refuses with exit code 2 and
    writes nothing. It never fabricates, estimates, or reuses stale
    numbers as if they were a fresh run.
  * Runs that violate conservation
    (calls_completed + calls_rejected == calls_offered) abort the
    benchmark with exit code 1 and no results file is written.

Exit codes: 0 ok, 2 usage error or refusal (core absent / bad input),
1 runtime error (core raised, invalid results, write failure).

Usage:
    python3 bench/bench.py [--seeds 42,7,123]
                           [--policies synapse,mcp_model]
                           [--scenarios small_calls,streaming]
                           [--out bench/results.json]
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

POLICIES = ("synapse", "mcp_model")
SCENARIOS = (
    "small_calls",
    "many_tools",
    "streaming",
    "hostile_results",
    "version_skew",
)
DEFAULT_SEEDS = (42, 7, 123)

DISCLAIMER = (
    "mcp_model is a modelled MCP-style JSON-RPC baseline (text frames, "
    "one request/response per call, initialize+tools/list handshake, no "
    "streaming, no per-tool tokens), modelled from MCP spec shapes. "
    "It is NOT a measurement of any real MCP implementation. Latency is "
    "in simulation ticks, not wall-clock time."
)


class CoreAbsent(Exception):
    """The Slice A core simulation is not available in this checkout."""


def load_core():
    """Return synapse.core.run_simulation or raise CoreAbsent.

    A missing ``synapse`` package / module / function is a refusal
    (exit 2). A core that exists but fails to import for another reason
    propagates as a real error (exit 1) -- it must not be disguised as
    "absent".
    """
    try:
        from synapse.core import run_simulation
    except ModuleNotFoundError as exc:
        if exc.name and (exc.name == "synapse" or exc.name.startswith("synapse.")):
            raise CoreAbsent(
                "core simulation absent: no 'synapse' package in this "
                "checkout (Slice A not merged yet?). Refusing to "
                "fabricate benchmark results."
            ) from exc
        raise
    except ImportError as exc:
        # e.g. synapse.core exists but has no run_simulation, or a
        # circular import inside the core. Distinguish "the function
        # simply is not there yet" (refusal) from a broken core (error).
        if "run_simulation" in str(exc):
            raise CoreAbsent(
                "core simulation absent: synapse.core has no "
                "run_simulation(). Refusing to fabricate benchmark results."
            ) from exc
        raise
    if not callable(run_simulation):
        raise CoreAbsent(
            "core simulation absent: synapse.core.run_simulation is not "
            "callable. Refusing to fabricate benchmark results."
        )
    return run_simulation


def _parse_csv(value, allowed, what):
    items = [part.strip() for part in value.split(",") if part.strip()]
    if not items:
        raise ValueError(f"no {what} given")
    unknown = [item for item in items if item not in allowed]
    if unknown:
        raise ValueError(
            f"unknown {what}: {', '.join(unknown)} "
            f"(choose from: {', '.join(allowed)})"
        )
    # De-duplicate, preserving order.
    seen = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


def _parse_seeds(value):
    seeds = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            seeds.append(int(part))
        except ValueError:
            raise ValueError(f"seed is not an integer: {part!r}") from None
    if not seeds:
        raise ValueError("no seeds given")
    return seeds


def validate_run(result, policy, scenario, seed):
    """Check one run's result dict; raise ValueError on any problem."""
    if not isinstance(result, dict):
        raise ValueError(
            f"run_simulation({policy!r}, {scenario!r}, seed={seed}) "
            f"returned {type(result).__name__}, expected dict"
        )
    # The result must be JSON-serialisable before we promise a file.
    try:
        json.dumps(result)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"result for {policy}/{scenario}/seed={seed} is not "
            f"JSON-serialisable: {exc}"
        ) from exc
    offered = result.get("calls_offered")
    completed = result.get("calls_completed")
    rejected = result.get("calls_rejected")
    if None not in (offered, completed, rejected):
        if completed + rejected != offered:
            raise ValueError(
                f"conservation violated for {policy}/{scenario}/"
                f"seed={seed}: completed ({completed}) + rejected "
                f"({rejected}) != offered ({offered}). Refusing to "
                f"publish invalid results."
            )


def summarise(runs):
    """Per (policy, scenario) means across seeds, computed from runs only."""
    groups = {}
    for run in runs:
        key = (run["policy"], run["scenario"])
        groups.setdefault(key, []).append(run["result"])
    summary = []
    numeric_keys = (
        "calls_offered", "calls_completed", "calls_rejected",
        "bytes_total", "bytes_per_call", "round_trips",
        "latency_ticks_mean", "latency_ticks_p95", "partial_results",
        "security_checks", "injection_payloads_blocked",
        "injection_payloads_passed",
    )
    for (policy, scenario) in sorted(groups):
        results = groups[(policy, scenario)]
        entry = {"policy": policy, "scenario": scenario,
                 "seeds": len(results)}
        for key in numeric_keys:
            values = [r[key] for r in results
                      if isinstance(r.get(key), (int, float))
                      and not isinstance(r.get(key), bool)]
            if values:
                entry[key + "_mean"] = statistics.fmean(values)
        summary.append(entry)
    return summary


def run_bench(run_simulation, policies, scenarios, seeds):
    """Execute policies x scenarios x seeds; return the results payload."""
    runs = []
    for policy in policies:
        for scenario in scenarios:
            for seed in seeds:
                result = run_simulation(policy, scenario, seed=seed)
                validate_run(result, policy, scenario, seed)
                runs.append({
                    "policy": policy,
                    "scenario": scenario,
                    "seed": seed,
                    "result": result,
                })
    return {
        "disclaimer": DISCLAIMER,
        "modelled_baseline": True,
        "policies": list(policies),
        "scenarios": list(scenarios),
        "seeds": list(seeds),
        "runs": runs,
        "summary": summarise(runs),
    }


def write_results(payload, out_path):
    """Write results JSON atomically (temp file + rename in same dir)."""
    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=out_dir, prefix=".results-",
                                    suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_path, out_path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def print_summary(payload, out_path, stream=None):
    stream = stream or sys.stdout
    print(DISCLAIMER, file=stream)
    print(file=stream)
    header = (f"{'policy':<10} {'scenario':<18} {'seeds':>5} "
              f"{'bytes/call':>11} {'round_trips':>12} "
              f"{'lat_mean':>9} {'lat_p95':>8} {'rejected':>9} "
              f"{'inj_blocked':>12} {'inj_passed':>11}")
    print(header, file=stream)
    print("-" * len(header), file=stream)
    for entry in payload["summary"]:
        def fmt(key, spec=".1f"):
            value = entry.get(key)
            return format(value, spec) if value is not None else "-"
        print(
            f"{entry['policy']:<10} {entry['scenario']:<18} "
            f"{entry['seeds']:>5} {fmt('bytes_per_call_mean'):>11} "
            f"{fmt('round_trips_mean'):>12} "
            f"{fmt('latency_ticks_mean_mean'):>9} "
            f"{fmt('latency_ticks_p95_mean'):>8} "
            f"{fmt('calls_rejected_mean'):>9} "
            f"{fmt('injection_payloads_blocked_mean'):>12} "
            f"{fmt('injection_payloads_passed_mean'):>11}",
            file=stream,
        )
    print(file=stream)
    print(f"wrote {out_path} "
          f"({len(payload['runs'])} runs: "
          f"{len(payload['policies'])} policies x "
          f"{len(payload['scenarios'])} scenarios x "
          f"{len(payload['seeds'])} seeds)", file=stream)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="bench.py",
        description="Run Synapse core policies x scenarios x seeds and "
                    "write bench/results.json. Refuses (exit 2) if the "
                    "core simulation is absent; never fabricates results.",
    )
    parser.add_argument(
        "--seeds", default=",".join(str(s) for s in DEFAULT_SEEDS),
        help="comma-separated integer seeds (default: %(default)s)")
    parser.add_argument(
        "--policies", default=",".join(POLICIES),
        help="comma-separated policies (default: %(default)s)")
    parser.add_argument(
        "--scenarios", default=",".join(SCENARIOS),
        help="comma-separated scenarios (default: %(default)s)")
    parser.add_argument(
        "--out", default=os.path.join(REPO_ROOT, "bench", "results.json"),
        help="output path (default: bench/results.json in the repo)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        policies = _parse_csv(args.policies, POLICIES, "policies")
        scenarios = _parse_csv(args.scenarios, SCENARIOS, "scenarios")
        seeds = _parse_seeds(args.seeds)
    except ValueError as exc:
        print(f"bench: {exc}", file=sys.stderr)
        return 2
    try:
        run_simulation = load_core()
    except CoreAbsent as exc:
        print(f"bench: {exc}", file=sys.stderr)
        return 2
    try:
        payload = run_bench(run_simulation, policies, scenarios, seeds)
        write_results(payload, args.out)
    except ValueError as exc:
        print(f"bench: error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # core raised / write failed: real error
        print(f"bench: error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print_summary(payload, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

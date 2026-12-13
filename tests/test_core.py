"""Thorough tests for slice A: framing, tokens, manifest, simulation.

The mcp_model baseline is a model from spec shapes, not a measurement of
any real MCP implementation; tests assert properties of the model only.
"""

import dataclasses
import json
import unittest

from synapse import (
    MAX_PAYLOAD_BYTES,
    POLICIES,
    SCENARIOS,
    Frame,
    FrameType,
    attenuate,
    decode_frame,
    decode_frames,
    encode_frame,
    issue_token,
    make_manifest,
    run_simulation,
    sign_manifest,
    verify_manifest,
    verify_token,
)
from synapse.framing import decode_varint, encode_varint

KEY = b"test-demo-key-not-a-secret"
REQUIRED_METRICS = {
    "policy", "scenario", "calls_offered", "calls_completed",
    "calls_rejected", "bytes_total", "bytes_per_call", "round_trips",
    "latency_ticks_mean", "latency_ticks_p95", "partial_results",
    "security_checks", "injection_payloads_blocked",
    "injection_payloads_passed",
}


class FramingTests(unittest.TestCase):
    def test_round_trip_all_frame_types(self):
        for ftype in FrameType:
            with self.subTest(ftype=ftype):
                wire = encode_frame(ftype, 7, b"payload")
                frame, consumed = decode_frame(wire)
                self.assertEqual(frame, Frame(ftype, 7, b"payload"))
                self.assertEqual(consumed, len(wire))

    def test_empty_payload_and_stream_zero(self):
        frame, _ = decode_frame(encode_frame(FrameType.HELLO, 0))
        self.assertEqual(frame.payload, b"")
        self.assertEqual(frame.stream_id, 0)

    def test_multiplexed_streams_round_trip(self):
        wire = b"".join(
            encode_frame(FrameType.RESULT_CHUNK, stream, bytes([stream]) * 10)
            for stream in (1, 2, 3, 2, 1)
        )
        frames = decode_frames(wire)
        self.assertEqual([f.stream_id for f in frames], [1, 2, 3, 2, 1])

    def test_decode_frame_reports_consumed_for_streaming_buffer(self):
        wire = encode_frame(FrameType.CALL, 1, b"a") + \
            encode_frame(FrameType.CALL, 2, b"bb")
        first, consumed = decode_frame(wire)
        second, consumed2 = decode_frame(wire[consumed:])
        self.assertEqual((first.stream_id, second.stream_id), (1, 2))
        self.assertEqual(consumed + consumed2, len(wire))

    def test_deterministic_encoding(self):
        self.assertEqual(encode_frame(FrameType.CALL, 300, b"x" * 300),
                         encode_frame(FrameType.CALL, 300, b"x" * 300))

    def test_varint_round_trip_boundaries(self):
        for value in (0, 1, 127, 128, 16_383, 16_384, 2**32, 2**63 - 1):
            encoded = encode_varint(value)
            decoded, pos = decode_varint(encoded)
            self.assertEqual((decoded, pos), (value, len(encoded)))

    def test_truncated_frames_rejected(self):
        wire = encode_frame(FrameType.CALL, 1, b"hello")
        for cut in range(len(wire)):
            with self.subTest(cut=cut):
                with self.assertRaises(ValueError):
                    decode_frame(wire[:cut])
        with self.assertRaises(ValueError):
            decode_frames(wire + b"\x03")  # trailing partial frame

    def test_unknown_frame_type_rejected(self):
        with self.assertRaises(ValueError):
            decode_frame(bytes([99, 0, 0]))
        with self.assertRaises(ValueError):
            encode_frame(99, 1, b"")

    def test_oversize_payload_rejected_both_directions(self):
        with self.assertRaises(ValueError):
            encode_frame(FrameType.CALL, 1, b"x" * (MAX_PAYLOAD_BYTES + 1))
        # Header announcing an oversize payload is rejected before buffering.
        header = bytes([FrameType.CALL]) + encode_varint(1) + \
            encode_varint(MAX_PAYLOAD_BYTES + 1)
        with self.assertRaises(ValueError):
            decode_frame(header)
        # Exactly at the cap is fine.
        frame, _ = decode_frame(
            encode_frame(FrameType.RESULT_CHUNK, 1, b"x" * MAX_PAYLOAD_BYTES))
        self.assertEqual(len(frame.payload), MAX_PAYLOAD_BYTES)

    def test_non_canonical_and_overlong_varints_rejected(self):
        with self.assertRaises(ValueError):
            decode_varint(b"\x80\x00")  # overlong encoding of 0
        with self.assertRaises(ValueError):
            decode_varint(b"\x80" * 10 + b"\x01")  # overflows 63 bits
        with self.assertRaises(ValueError):
            decode_varint(b"\x80")  # truncated

    def test_invalid_stream_ids_rejected(self):
        for bad in (-1, 2**63, "1", 1.5, True):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    encode_frame(FrameType.CALL, bad, b"")


class TokenTests(unittest.TestCase):
    def setUp(self):
        self.token = issue_token(KEY, "forecast", {"read", "history"},
                                 expiry_tick=100, nonce="n-1", max_calls=5)

    def test_issue_and_verify(self):
        self.assertTrue(verify_token(KEY, self.token, tool="forecast",
                                     required_scope="read", now_tick=50,
                                     calls_used=0))
        self.assertEqual(self.token.scopes, frozenset({"read", "history"}))

    def test_tampering_rejected(self):
        for changes in ({"tool": "admin"}, {"scopes": frozenset({"read", "admin"})},
                        {"expiry_tick": 9999}, {"nonce": "n-2"},
                        {"max_calls": 999}, {"signature": "0" * 64}):
            with self.subTest(changes=changes):
                forged = dataclasses.replace(self.token, **changes)
                self.assertFalse(verify_token(KEY, forged))

    def test_wrong_key_tool_scope_rejected(self):
        self.assertFalse(verify_token(b"other-key", self.token))
        self.assertFalse(verify_token(KEY, self.token, tool="other_tool"))
        self.assertFalse(verify_token(KEY, self.token, required_scope="admin"))

    def test_expiry_boundary(self):
        self.assertTrue(verify_token(KEY, self.token, now_tick=100))
        self.assertFalse(verify_token(KEY, self.token, now_tick=101))

    def test_max_calls_budget(self):
        self.assertTrue(verify_token(KEY, self.token, calls_used=4))
        self.assertFalse(verify_token(KEY, self.token, calls_used=5))

    def test_attenuate_narrows_and_still_verifies(self):
        child = attenuate(KEY, self.token, scopes={"read"}, expiry_tick=50,
                          max_calls=2)
        self.assertTrue(verify_token(KEY, child, required_scope="read",
                                     now_tick=50, calls_used=1))
        self.assertFalse(verify_token(KEY, child, required_scope="history"))
        self.assertEqual(child.nonce, self.token.nonce)

    def test_attenuate_equal_is_allowed(self):
        child = attenuate(KEY, self.token)
        self.assertEqual(child, self.token)

    def test_attenuate_widening_raises(self):
        with self.assertRaises(ValueError):
            attenuate(KEY, self.token, scopes={"read", "history", "admin"})
        with self.assertRaises(ValueError):
            attenuate(KEY, self.token, expiry_tick=101)
        with self.assertRaises(ValueError):
            attenuate(KEY, self.token, max_calls=6)
        with self.assertRaises(ValueError):
            attenuate(KEY, self.token, max_calls=0)

    def test_attenuate_forged_parent_raises(self):
        forged = dataclasses.replace(self.token, scopes=frozenset({"admin"}))
        with self.assertRaises(ValueError):
            attenuate(KEY, forged, scopes={"read"})

    def test_dict_round_trip(self):
        from synapse import CapabilityToken
        clone = CapabilityToken.from_dict(self.token.to_dict())
        self.assertEqual(clone, self.token)
        self.assertTrue(verify_token(KEY, clone))

    def test_invalid_issue_arguments_raise(self):
        for kwargs in ({"tool": ""}, {"scopes": {""}}, {"expiry_tick": -1},
                       {"nonce": ""}, {"max_calls": 0}):
            base = dict(tool="t", scopes={"read"}, expiry_tick=10,
                        nonce="n", max_calls=1)
            base.update(kwargs)
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    issue_token(KEY, **base)
        with self.assertRaises(ValueError):
            issue_token(b"", "t", {"read"}, 10, "n", 1)


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest = make_manifest(
            "weather", "1.2.0",
            [{"name": "forecast", "scopes": ["read"], "schema_version": 3},
             {"name": "alerts", "scopes": ["read"], "schema_version": 3}],
            sandbox_level="container")
        self.signed = sign_manifest(KEY, self.manifest)

    def test_sign_and_verify(self):
        self.assertTrue(verify_manifest(KEY, self.signed))
        self.assertNotIn("signature", self.manifest)  # input not mutated

    def test_tampering_fails_verification(self):
        import copy
        variants = []
        added = copy.deepcopy(self.signed)
        added["tools"].append({"name": "shell", "scopes": ["admin"]})
        variants.append(added)
        widened = copy.deepcopy(self.signed)
        widened["tools"][0]["scopes"] = ["read", "admin"]
        variants.append(widened)
        versioned = copy.deepcopy(self.signed)
        versioned["version"] = "9.9.9"
        variants.append(versioned)
        attested = copy.deepcopy(self.signed)
        attested["attestation"]["sandbox_level"] = "microvm"
        variants.append(attested)
        for variant in variants:
            self.assertFalse(verify_manifest(KEY, variant))

    def test_wrong_key_and_missing_signature(self):
        self.assertFalse(verify_manifest(b"other-key", self.signed))
        self.assertFalse(verify_manifest(KEY, self.manifest))
        self.assertFalse(verify_manifest(KEY, {"signature": "0" * 64}))
        self.assertFalse(verify_manifest(KEY, "not a dict"))

    def test_canonical_form_ignores_key_order(self):
        reordered = dict(reversed(list(self.signed.items())))
        self.assertTrue(verify_manifest(KEY, reordered))


class SimulationTests(unittest.TestCase):
    def test_all_combinations_metrics_and_conservation(self):
        for policy in POLICIES:
            for scenario in SCENARIOS:
                with self.subTest(policy=policy, scenario=scenario):
                    result = run_simulation(policy, scenario)
                    self.assertTrue(REQUIRED_METRICS <= result.keys())
                    self.assertEqual(result["policy"], policy)
                    self.assertEqual(result["scenario"], scenario)
                    self.assertEqual(
                        result["calls_completed"] + result["calls_rejected"],
                        result["calls_offered"])
                    self.assertGreater(result["bytes_total"], 0)
                    self.assertAlmostEqual(
                        result["bytes_per_call"],
                        round(result["bytes_total"] / result["calls_offered"], 2))
                    json.dumps(result)  # JSON-serialisable

    def test_modelled_labelling_present(self):
        for policy in POLICIES:
            result = run_simulation(policy, "small_calls")
            self.assertTrue(result["modelled"])
            self.assertIn("model", result["baseline_label"].lower())
        self.assertIn("not a measurement",
                      run_simulation("mcp_model", "small_calls")["baseline_label"])

    def test_deterministic_same_seed_and_seed_sensitivity(self):
        for policy in POLICIES:
            self.assertEqual(run_simulation(policy, "hostile_results", seed=7),
                             run_simulation(policy, "hostile_results", seed=7))
        self.assertNotEqual(
            run_simulation("synapse", "small_calls", seed=1)["bytes_total"],
            run_simulation("synapse", "small_calls", seed=2)["bytes_total"])

    def test_identical_workload_offered_across_policies(self):
        for scenario in SCENARIOS:
            self.assertEqual(
                run_simulation("synapse", scenario)["calls_offered"],
                run_simulation("mcp_model", scenario)["calls_offered"])

    def test_small_calls_synapse_wins_bytes_and_round_trips(self):
        syn = run_simulation("synapse", "small_calls")
        mcp = run_simulation("mcp_model", "small_calls")
        self.assertLess(syn["bytes_total"], mcp["bytes_total"])
        self.assertLess(syn["round_trips"], mcp["round_trips"])
        # Honest cost: synapse pays security checks the model does not.
        self.assertGreater(syn["security_checks"], mcp["security_checks"])

    def test_streaming_partial_results_only_synapse(self):
        syn = run_simulation("synapse", "streaming")
        mcp = run_simulation("mcp_model", "streaming")
        self.assertGreater(syn["partial_results"], 0)
        self.assertEqual(mcp["partial_results"], 0)
        self.assertEqual(syn["calls_completed"], syn["calls_offered"])

    def test_hostile_results_blocked_vs_passed(self):
        syn = run_simulation("synapse", "hostile_results")
        mcp = run_simulation("mcp_model", "hostile_results")
        self.assertGreater(syn["injection_payloads_blocked"], 0)
        self.assertEqual(syn["injection_payloads_passed"], 0)
        self.assertEqual(syn["calls_rejected"],
                         syn["injection_payloads_blocked"])
        self.assertGreater(mcp["injection_payloads_passed"], 0)
        self.assertEqual(mcp["injection_payloads_blocked"], 0)
        self.assertEqual(mcp["calls_completed"], mcp["calls_offered"])
        # Same hostile count in the identical workload.
        self.assertEqual(syn["injection_payloads_blocked"],
                         mcp["injection_payloads_passed"])

    def test_version_skew_negotiation(self):
        syn = run_simulation("synapse", "version_skew")
        mcp = run_simulation("mcp_model", "version_skew")
        self.assertGreater(syn["calls_completed"], mcp["calls_completed"])
        self.assertGreater(syn["calls_rejected"], 0)  # v1 refused cleanly
        self.assertGreater(mcp["calls_rejected"], syn["calls_rejected"])

    def test_many_tools_completes_under_both(self):
        for policy in POLICIES:
            result = run_simulation(policy, "many_tools")
            self.assertEqual(result["calls_completed"],
                             result["calls_offered"])

    def test_invalid_policy_and_scenario_raise(self):
        with self.assertRaises(ValueError):
            run_simulation("carrier_pigeon", "small_calls")
        with self.assertRaises(ValueError):
            run_simulation("synapse", "everything_at_once")


if __name__ == "__main__":
    unittest.main()

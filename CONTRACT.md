# Synapse Protocol — binding slice contract

Crazy slate 9. GeltraxGT only. Research toy / simulation: modelled MCP-style
JSON-RPC baseline, NOT a measurement of any real MCP implementation. State
that everywhere numbers appear.

Idea: better-than-MCP agent/tool communication — binary framing instead of
JSON-RPC text, per-tool capability tokens (attenuable, expiring), streaming
partial results, multiplexed calls on one connection, schema
negotiation/versioning, credit-based backpressure, signed tool manifests,
sandbox attestation claims.

## Slice A — core (clone synapse-protocol-a, branch slice-a-core)
Package `synapse/` Python stdlib only:
- `synapse/framing.py`: binary frames. Frame types HELLO, HELLO_ACK, CALL,
  RESULT_CHUNK, RESULT_END, ERROR, CREDIT, CANCEL, MANIFEST. Varint length,
  stream id (multiplexing), encode_frame/decode_frame(s) round-trip, reject
  truncated/oversize/unknown-type frames with ValueError. Deterministic.
- `synapse/tokens.py`: capability tokens. HMAC-SHA256 signed (demo key
  supplied by caller; never hardcode a real secret), fields tool, scopes
  (frozenset), expiry tick, nonce, max_calls. issue_token/verify_token;
  attenuate() may only narrow scopes/shorten expiry/lower max_calls, widening
  raises. Verify rejects tamper, expiry, wrong tool, missing scope.
- `synapse/manifest.py`: tool manifest canonical JSON + HMAC signature,
  sign_manifest/verify_manifest; tamper (added tool, widened scope, version
  change) fails verification. Attestation claim field (sandbox level) is
  data, not proof — document that.
- `synapse/core.py`: `run_simulation(policy, scenario, seed=42) -> dict`
  JSON-serialisable. Policies: `synapse`, `mcp_model` (JSON-RPC shaped:
  text frames, one request/response per call, initialize+tools/list
  handshake, no streaming, no per-tool tokens — modelled from spec shapes,
  labelled as model). Scenarios: `small_calls`, `many_tools`, `streaming`,
  `hostile_results` (tool results carrying injection payloads / oversize /
  scope-escalation attempts — synapse rejects/counts, mcp_model passes
  through counted), `version_skew` (schema negotiation: synapse negotiates
  down or refuses cleanly; mcp_model fails calls). Identical seeded workload
  per policy. Metrics at least: policy, scenario, calls_offered,
  calls_completed, calls_rejected, bytes_total, bytes_per_call, round_trips,
  latency_ticks_mean, latency_ticks_p95, partial_results, security_checks,
  injection_payloads_blocked, injection_payloads_passed. Conservation:
  completed+rejected == offered (state any exception).
- `synapse/__init__.py` exports. `tests/test_core.py` thorough unittest.
Honest expectation to test, not assume: synapse wins bytes/round-trips on
many small calls and streaming; loses on simplicity/debuggability (unmeasured)
and pays security-check overhead; hostile scenario only helps if host checks.

## Slice B — spec/bench/CLI (clone synapse-protocol-b, branch slice-b-spec)
- `SPEC.md` RFC-style, explicitly not IETF: framing, handshake/schema
  negotiation, capability tokens, streaming, multiplexing, credit
  backpressure, signed manifests, attestation, error model, versioning,
  measurement rules, honest limits (HMAC demo signing is not PKI; binary
  hurts debuggability; modelled baseline).
- `THREAT_MODEL.md`: prompt injection via tool results, confused deputy,
  token theft/replay, manifest tampering, sandbox attestation forgery,
  resource exhaustion, what synapse does/does not solve.
- `WHY_NOT_YET.md`: why not replace MCP now — ecosystem/network effects,
  installed base, tooling/debuggability, migration cost years, standardisation.
- `bench/bench.py`: runs core policies x scenarios x seeds, writes
  `bench/results.json`; if core absent, refuse exit 2, never fabricate.
- `bin/synapse` executable CLI: demo|bench|sim, exit 0 ok / 2 usage-or-refusal
  / 1 error. `tests/test_cli.py`.

## Slice C — demo (clone synapse-protocol-c, branch slice-c-demo)
- `index.html` redirect to `web/`; `web/index.html`+css/js zero external
  resources: agent <-> tool calls streaming partial results, multiplexed
  streams, token scope badges, hostile result blocked visual, synapse vs
  MCP-model toggle on same seeded workload, counters in words, labelled
  in-browser simulation (bench authoritative), keyboard + reduced-motion,
  loading state. `tests/test_web.py` static checks (files exist, no external
  URLs, key labels present).

## Integration (coordinator)
Real benchmark into README with honest losses, screenshots/GIF from headless
Chromium, favicon, exec-bit fix (100755 remote), fresh-clone tests, CI green
3.10+3.12, Pages 200. No backdating, no credentials, MIT.

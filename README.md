# Synapse Protocol

Better-than-MCP agent/tool communication, explored as a research toy:
binary framing instead of JSON-RPC text, per-tool capability tokens
(attenuable, expiring, call-limited), streaming partial results,
multiplexed calls on one connection, schema negotiation, credit-based
backpressure, signed tool manifests, sandbox attestation claims.

**Live demo:** https://geltraxgt.github.io/synapse-protocol/
**Spec:** [SPEC.md](SPEC.md) · **Threat model:** [THREAT_MODEL.md](THREAT_MODEL.md) · **Why not yet:** [WHY_NOT_YET.md](WHY_NOT_YET.md)

![Demo](docs/screenshots/demo.png)
![Streaming](docs/screenshots/streaming.gif)

> **Modelled baseline, not a measurement.** `mcp_model` is a modelled
> MCP-style JSON-RPC baseline (text frames, one request/response per call,
> initialize + tools/list handshake, no streaming, no per-tool tokens),
> modelled from MCP spec shapes. No real MCP implementation was run for
> these numbers. Latency is simulation ticks, not wall-clock time.

## Design

- **Framing** (`synapse/framing.py`): 9 frame types (HELLO, HELLO_ACK,
  CALL, RESULT_CHUNK, RESULT_END, ERROR, CREDIT, CANCEL, MANIFEST),
  LEB128 varint length, multiplexed stream ids; truncated / oversize /
  unknown-type frames rejected.
- **Capability tokens** (`synapse/tokens.py`): HMAC-SHA256 signed, scoped
  per tool, expiring, call-limited. Attenuation may only narrow — widening
  raises. Caller supplies the key; no secret is hardcoded.
- **Signed manifests** (`synapse/manifest.py`): canonical JSON + HMAC;
  adding a tool, widening a scope, or changing version/attestation breaks
  verification. Attestation is a claim (data), not proof.
- **Simulation** (`synapse/core.py`): `run_simulation(policy, scenario,
  seed=42)`, identical seeded workload per policy, conservation
  completed + rejected = offered.

## Benchmark (real run, `bench/results.json`, 2 policies × 5 scenarios × 3 seeds, means)

| scenario | synapse bytes/call / round trips | mcp_model bytes/call / round trips | headline |
|---|---:|---:|---|
| small_calls | **154.7 / 14** | 317.9 / 202 | ~2× fewer bytes, 14× fewer round trips |
| many_tools | **258.2 / 9** | 410.2 / 122 | handshake + schema listing dominates the model |
| streaming | 10,160.7 / **4** | **10,279.0** / 42 | 372 partial results vs 0; bytes barely move — payload is payload |
| hostile_results | **4,621.7 / 8** | 13,725.2 / 102 | injection blocked 28/28 vs passed 28/28 |
| version_skew | **150.9 / 8**, 82.3/100 completed | 267.2 / 102, 32.7/100 completed | negotiation vs exact-match failure |

## Honest reading

- **Round trips are the real win**, bytes second. Multiplexing + streaming
  collapse per-call round trips; binary framing roughly halves small-call
  bytes. On streaming payloads bytes barely move (10,161 vs 10,279) —
  framing cannot shrink the data itself.
- **Latency does not improve in this model.** Mean latency ties at 3.0 ticks
  in most scenarios and synapse is *worse* on streaming (5.0 vs 3.7) —
  chunking and security checks cost ticks. Anyone selling this as a latency
  protocol on these numbers is lying.
- **Security is bought with checks and rejections:** 81–401 security checks
  per run, and hostile calls are rejected (72/100 completed vs 100/100) —
  that is the point, but it is a real availability cost, and it only helps
  if the host actually screens results. A token system the host ignores
  protects nothing.
- **Version-skew win is partly by construction:** the model gives synapse
  overlap negotiation and mcp_model exact-match only. Real MCP does
  protocol-version negotiation; the modelled gap is schema-level skew.
- **HMAC demo signing is not PKI.** Shared-secret signing proves nothing
  between mutually distrusting parties; production needs asymmetric
  signatures and key distribution — unsolved here. Binary framing also
  hurts debuggability: you cannot read it in a log.
- **Why not replace MCP now:** ecosystem and network effects. See
  [WHY_NOT_YET.md](WHY_NOT_YET.md) — migration is measured in years, and
  the incumbent can adopt streaming/tokens incrementally.

## Run it

```sh
./bin/synapse demo    # comparison table
./bin/synapse bench   # writes bench/results.json
./bin/synapse sim     # one simulation as JSON
python3 -m unittest discover -s tests -v
```

Exit codes: 0 ok, 2 usage/refusal (including bench refusing to fabricate
without the core), 1 error. Python standard library only.

## Limits

Research toy / simulation. Invented tick costs, modelled baseline, HMAC
instead of PKI, attestation as data, no transport, no real MCP measured.
Crazy slate 9. MIT.

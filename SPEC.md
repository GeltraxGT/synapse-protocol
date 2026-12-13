# Synapse Protocol — Specification (Experimental)

```
Title:    Synapse Protocol: binary, capability-scoped agent/tool communication
Author:   GeltraxGT
Date:     2026-12-13
Status:   Experimental research toy / simulation
```

> **This is not an IETF document.** It has no RFC number, was not reviewed
> by the IETF, IRTF, or any standards body, and must not be cited as an
> RFC. It borrows RFC *style* (numbered sections, normative keywords) only
> to make the design precise enough to argue with. There are no independent
> implementations and no interoperability claim.
>
> **Modelled baseline.** Every comparison in this repository is against a
> *modelled* MCP-style JSON-RPC baseline (`mcp_model`): text frames, one
> request/response per call, an initialize + tools/list handshake, no
> streaming, no per-tool tokens, modelled from MCP spec shapes. It is
> **not a measurement of any real MCP implementation**, and numbers from
> this repository must never be presented as such.

## Abstract

Synapse is a proposed agent↔tool communication protocol intended to explore
what changes if the transport is designed for many small, streaming,
security-scoped tool calls instead of request/response text RPC: binary
framing instead of JSON-RPC text, per-tool capability tokens that can only
be attenuated (narrowed), streaming partial results, multiplexed calls on
one connection, schema negotiation/versioning, credit-based backpressure,
signed tool manifests, and sandbox attestation claims.

This document specifies the design at the level the reference simulation
(`synapse/`, Slice A) implements. Where the exact byte layout is not yet
frozen for interop, this document says so explicitly (§13) rather than
inventing precision the code does not have.

## 1. Status and scope

- Research toy / simulation. Not production software, not a standard, not
  a proposal submitted anywhere.
- The reference implementation is Python, standard library only.
- Out of scope: transport security (TLS or equivalent), identity/key
  distribution, discovery/registry, billing, and the semantics of any
  particular tool. Synapse moves calls and results; it does not decide
  whether a tool *should* be trusted.

## 2. Terminology

The keywords MUST, MUST NOT, SHOULD, SHOULD NOT, and MAY are used in their
usual normative sense (as in RFC 2119 / RFC 8174) to distinguish invariants
from preferences. Using them does not make this an IETF document.

- **Host**: the agent-side process that decides which tools may be called,
  issues capability tokens, and consumes results.
- **Tool server**: the process that advertises tools (via a manifest) and
  executes calls.
- **Call**: one invocation of one tool, identified within a connection by
  a stream id.
- **Capability token**: a signed, expiring, scope-limited authorisation
  for a specific tool (§6).
- **Manifest**: a signed description of a tool server's tools, scopes, and
  schema versions (§10).
- **Tick**: the simulation's discrete time unit. Expiry and latency are
  expressed in ticks, not wall-clock seconds, so runs are deterministic.

## 3. Architecture overview

```
  Host (agent)                                  Tool server
  ┌────────────────┐   HELLO / HELLO_ACK        ┌────────────────┐
  │ token issuer   │ ─────────────────────────► │ manifest       │
  │ schema negoti- │ ◄───────────────────────── │ tool executors │
  │  ation         │   MANIFEST (signed)        │ sandbox claim  │
  │ result checker │   CALL (stream id, token)  │                │
  │                │ ─────────────────────────► │                │
  │                │   RESULT_CHUNK* RESULT_END │                │
  │                │ ◄───────────────────────── │                │
  │                │   CREDIT / CANCEL / ERROR  │                │
  └────────────────┘ ◄────────────────────────► └────────────────┘
        one connection, many multiplexed streams
```

Design bets, stated as hypotheses to test, not conclusions:

1. Binary framing plus multiplexing reduces bytes and round trips on many
   small calls versus text request/response.
2. Streaming partial results reduces time-to-first-result on long calls.
3. Per-tool, attenuable capability tokens make least-privilege the default
   shape of a call instead of an application-level afterthought.
4. Credit-based backpressure bounds memory when a tool produces faster
   than the host consumes.

Known costs, also by design: binary frames hurt debuggability (no
`tcpdump`-and-read, no hand-typed requests), tokens and manifests add
key-management surface, and every security check is overhead on the hot
path. §13 and `WHY_NOT_YET.md` expand on this.

## 4. Framing

### 4.1 Frame types

| Type          | Direction        | Purpose                                            |
|---------------|------------------|----------------------------------------------------|
| `HELLO`       | host → server    | Open connection, offer schema versions (§5)        |
| `HELLO_ACK`   | server → host    | Accept/refuse, select schema version (§5)          |
| `MANIFEST`    | server → host    | Signed tool manifest (§10)                         |
| `CALL`        | host → server    | Invoke a tool on a stream, carrying a token (§6)   |
| `RESULT_CHUNK`| server → host    | One partial result for a stream (§7)               |
| `RESULT_END`  | server → host    | Final result / end of stream (§7)                  |
| `ERROR`       | either           | Structured failure for a stream or connection (§12)|
| `CREDIT`      | host → server    | Grant result-flow credit for a stream (§9)         |
| `CANCEL`      | host → server    | Abandon a stream; server SHOULD stop work          |

Unknown frame types MUST be rejected, not skipped: silently skipping a
frame a peer thought was a `CALL` or `CANCEL` desynchronises both sides'
view of which calls exist.

### 4.2 Frame structure (logical)

Each frame carries, at minimum:

- a **frame type** (one of §4.1),
- a **stream id** identifying the multiplexed call it belongs to
  (connection-level frames such as `HELLO` use a reserved id),
- a **varint-encoded length** prefix for the payload, and
- the **payload** (tool arguments, result chunk, token, manifest, etc.).

The reference implementation (`synapse/framing.py`) is authoritative for
the exact byte layout in this toy; encode/decode round-trips MUST be
deterministic (same frame in, same bytes out). The layout is **not frozen**
for third-party interop (§13).

### 4.3 Rejection rules

A receiver MUST reject, with an error and without dispatching to a tool:

- **truncated** frames (declared length beyond available bytes),
- **oversize** frames (declared length above the negotiated maximum), and
- **unknown-type** frames.

Oversize rejection MUST happen from the length prefix, before buffering
the payload; otherwise the length prefix is itself a memory-exhaustion
vector (see `THREAT_MODEL.md`, resource exhaustion).

## 5. Handshake and schema negotiation

1. Host sends `HELLO` offering the schema versions it supports, its
   maximum frame size, and its initial credit window (§9).
2. Server replies `HELLO_ACK` selecting the highest mutually supported
   schema version, or refuses cleanly with `ERROR` if there is no overlap.
   "Refuses cleanly" means: no calls are accepted, no partial state is
   left, and the host can tell *version refusal* apart from a crash.
3. Server sends its signed `MANIFEST` (§10). The host MUST verify the
   manifest signature before issuing any token based on it.
4. Only then may the host send `CALL` frames.

Negotiating *down* to an older shared version is preferred over failing,
provided the older version does not drop a security property the host
requires (e.g. token verification); if it would, the host MUST refuse
instead. The `version_skew` simulation scenario exercises both paths:
Synapse negotiates down or refuses cleanly, while the modelled baseline
fails calls. That is a statement about the model, not about real MCP
version handling.

## 6. Capability tokens

A capability token authorises calls to **one tool**, with a bounded set of
scopes, for a bounded time, a bounded number of times.

### 6.1 Fields

| Field       | Meaning                                                        |
|-------------|----------------------------------------------------------------|
| `tool`      | The single tool this token may call                            |
| `scopes`    | A set of permitted scopes (e.g. `read`, `write`)               |
| `expiry`    | Expiry tick; verification at or after expiry MUST fail         |
| `nonce`     | Unique value distinguishing otherwise-identical tokens         |
| `max_calls` | Maximum number of calls this token may authorise               |
| signature   | HMAC-SHA256 over the canonical encoding of the above fields    |

The signing key is supplied by the caller. The reference implementation
MUST NOT hardcode a real secret; demo keys in tests/benchmarks are demo
keys and must be labelled as such.

### 6.2 Issue, verify, attenuate

- `issue_token(...)` creates a token signed with the host's key.
- `verify_token(...)` MUST reject: a tampered token (signature mismatch),
  an expired token, a token presented for the wrong tool, and a call
  requiring a scope the token does not carry.
- `attenuate(token, ...)` derives a *narrower* token for delegation. It
  MAY only narrow `scopes`, shorten `expiry`, or lower `max_calls`.
  Any attempt to widen scopes, extend expiry, or raise `max_calls` MUST
  raise an error, not silently clamp. Silent clamping would let a caller
  believe it delegated more authority than it did — or, read the other
  way, hide a bug where code *intended* to widen.

### 6.3 Honest limits of the token design

- **HMAC is not PKI.** HMAC-SHA256 is symmetric: anyone who can verify a
  token can also forge one. That is acceptable in a single-host simulation
  and unacceptable as a multi-party trust design. A real version needs
  asymmetric signatures (host signs, server verifies with a public key)
  or an equivalent separation. This specification does not pretend the
  demo signing is that.
- Tokens are **bearer** credentials: possession is authority. Theft and
  replay are mitigated (expiry, `max_calls`, nonce) but not eliminated;
  there is no channel binding in this design. See `THREAT_MODEL.md`.
- A token constrains *which tool, which scopes, how long, how often*. It
  says nothing about whether the arguments are wise or the result is true.

## 7. Streaming partial results

A call's result MAY arrive as zero or more `RESULT_CHUNK` frames followed
by exactly one `RESULT_END` (or one `ERROR`) on the same stream.

- Chunks are ordered within a stream; ordering across streams is not
  guaranteed (that is the point of multiplexing, §8).
- A partial result is explicitly partial. Hosts MUST NOT present or act on
  a chunk as if it were the final result; the simulation counts partial
  results separately (`partial_results`) for exactly this reason.
- A host that no longer wants a stream sends `CANCEL`; late chunks for a
  cancelled stream MUST be discarded, not delivered.

The modelled baseline has no streaming: one request, one response. Any
latency advantage measured here is an advantage over that model.

## 8. Multiplexing

Many calls share one connection, distinguished by stream id.

- Stream ids are unique among concurrently open streams on a connection
  and MUST NOT be reused until the previous stream on that id has ended
  (`RESULT_END`, `ERROR`, or `CANCEL` acknowledged by silence/timeout in
  the simulation's tick model).
- Multiplexing removes per-call connection/handshake round trips; it also
  creates head-of-line and fairness questions the simulation only partly
  models. One slow or hostile stream MUST NOT be able to starve others
  indefinitely — credit (§9) is per-stream for this reason.

## 9. Credit-based backpressure

- The host grants each stream a credit window: the number of result
  chunks (or bytes, implementation-defined in the toy) the server may
  send before waiting.
- The server MUST NOT send result data beyond granted credit. Sending
  beyond credit is a protocol violation and the host MAY cancel the
  stream.
- The host grants more credit with `CREDIT` frames as it consumes.
- Zero credit is a legitimate steady state (paused stream), not an error.

Credit bounds the memory a fast/hostile producer can force on the host.
It does not bound CPU the server spends producing, nor total work across
many streams; per-connection stream limits are a deployment policy this
toy does not fix.

## 10. Signed tool manifests

A manifest describes what a tool server offers: tool names, their scopes,
schema versions, and an attestation claim (§11).

- The manifest is canonicalised (canonical JSON in the reference
  implementation) and signed with HMAC-SHA256 (`sign_manifest` /
  `verify_manifest`).
- Verification MUST fail on any tampering, including: an added tool, a
  widened scope on an existing tool, or a changed version field. "Mostly
  the same manifest" is a different manifest.
- The host MUST verify before trusting: issuing tokens from an unverified
  manifest is issuing authority based on an unauthenticated claim.
- The HMAC caveat of §6.3 applies identically: symmetric signing proves
  "someone with the shared key signed this", not "this named publisher
  signed this". Key distribution is out of scope and unsolved here.

## 11. Sandbox attestation claims

A manifest MAY carry an attestation claim field (e.g. a sandbox level:
none / process / container / VM).

- The claim is **data, not proof**. In this design nothing verifies that
  the server actually runs in the claimed sandbox; there is no hardware
  quote, no measured boot, no third-party attester.
- Hosts MAY use the claim as one input to a trust decision, and MUST NOT
  treat it as evidence on its own. A forged claim is indistinguishable
  from a real one at this layer (`THREAT_MODEL.md`).
- A production design would need real remote attestation bound to the
  connection and the manifest hash. That is named here as future work,
  not claimed as present.

## 12. Error model

Failures are reported with `ERROR` frames carrying a machine-readable
category and a human-readable message. Categories in the reference design:

| Category            | Meaning                                             |
|---------------------|-----------------------------------------------------|
| `framing`           | Truncated / oversize / unknown-type frame (§4.3)    |
| `version`           | No mutually supported schema version (§5)           |
| `token`             | Tampered, expired, wrong-tool, or under-scoped token|
| `manifest`          | Manifest signature verification failed (§10)        |
| `scope`             | Call requires a scope the token does not grant      |
| `credit`            | Result data sent beyond granted credit (§9)         |
| `tool`              | The tool itself failed; arguments/result problem    |
| `cancelled`         | Stream cancelled by the host                        |

Rules:

- Errors are per-stream where possible; a single bad call MUST NOT tear
  down unrelated multiplexed streams. Connection-level errors (framing
  desynchronisation, version refusal) are the exception.
- Error messages MUST NOT leak secrets (keys, other tools' tokens, host
  internals). The category is for the host's logic; the message is for a
  human debugging, and humans paste logs into bug reports.
- Rejected calls are counted, not hidden: in simulation metrics,
  `calls_completed + calls_rejected == calls_offered` (conservation,
  §14), so an error path cannot make work silently disappear.

## 13. Versioning and honest limits

- Schema versions are negotiated per connection (§5); there is no global
  "Synapse version" a deployment can assume.
- The exact frame byte layout, token encoding, and manifest
  canonicalisation are defined by the reference implementation and are
  **not frozen**. Two independent implementations written from this
  document alone would probably not interoperate. Freezing a wire format
  is what a real standardisation process (with review this toy has not
  had) would be for.
- **HMAC demo signing is not PKI** (§6.3, §10).
- **Binary framing hurts debuggability.** JSON-RPC text can be read in a
  log, typed by hand, and diffed. Synapse frames need tooling to inspect,
  and that tooling does not exist outside this repository.
- **Attestation is a claim, not proof** (§11).
- **The baseline is modelled** (see the banner at the top). Nothing here
  measures a real MCP implementation, a real network, or real tool
  latency; ticks are simulation units.
- Security checks cost: token verification, manifest verification, and
  result checking are overhead the modelled baseline does not pay. Where
  Synapse loses on latency/bytes because of them, the benchmark must say
  so (§14).

## 14. Measurement rules

These rules bind any numbers published from this repository (benchmark,
README, demo):

1. **Identical seeded workload per policy.** `synapse` and `mcp_model`
   run the same offered calls under the same seed; only the protocol
   policy differs.
2. **Conservation.** `calls_completed + calls_rejected == calls_offered`
   for every run, or the exception is stated next to the numbers.
3. **Label the model.** Every table/figure states that `mcp_model` is a
   modelled MCP-style baseline, not a measurement of real MCP.
4. **Publish losses.** Scenarios where Synapse is worse (bytes, latency,
   round trips, or unmeasured simplicity/debuggability) are reported with
   the same prominence as wins.
5. **No fabricated numbers.** If the core simulation is absent, the
   benchmark refuses to run (exit 2) rather than emitting placeholder
   results. `bench/results.json` is only ever written from real runs of
   `synapse.core.run_simulation`.
6. **Metrics minimum.** Each run reports at least: policy, scenario,
   calls offered/completed/rejected, total bytes, bytes per call, round
   trips, mean and p95 latency in ticks, partial results, security
   checks performed, and injection payloads blocked vs passed.
7. **Hostile results are counted honestly.** In `hostile_results`, tool
   results carrying injection payloads / oversize / scope-escalation
   attempts are counted as blocked only where a check actually blocked
   them, and as passed where they passed. The protocol helps only if the
   host checks (`THREAT_MODEL.md`).

## 15. Security considerations

See `THREAT_MODEL.md` for the full analysis: prompt injection via tool
results, confused deputy, token theft/replay, manifest tampering,
attestation forgery, and resource exhaustion — including what Synapse
does not solve. The short version: Synapse narrows *authority* (tokens,
scopes, manifests, credit) and structures *data flow* (framing, streams).
It does not make tool output trustworthy, and no framing format can.

## 16. IANA considerations

None. This document is not an IETF document and requests no registries,
code points, or port assignments.

## 17. References

- Model Context Protocol specification — the spec *shapes* (initialize,
  tools/list, JSON-RPC request/response) that `mcp_model` is modelled
  from. Referenced as the baseline's inspiration, not measured.
- RFC 2119 / RFC 8174 — normative keyword conventions borrowed in §2.
- `CONTRACT.md` — the binding slice contract for this repository.
- `THREAT_MODEL.md`, `WHY_NOT_YET.md` — companion documents in this repo.

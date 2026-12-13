# Synapse Protocol — Threat Model

> Research toy / simulation. The comparison baseline (`mcp_model`) is a
> *modelled* MCP-style JSON-RPC baseline, **not a measurement of any real
> MCP implementation**. Statements below about what "the baseline" does
> are statements about that model.

This document asks, for each threat: what can an attacker do, what does
Synapse's design (binary framing, per-tool attenuable capability tokens,
streaming, multiplexing, credit backpressure, signed manifests,
attestation claims — see `SPEC.md`) actually do about it, and what
remains unsolved. The honest summary up front:

**Synapse narrows authority and structures data flow. It does not make
tool output trustworthy, it does not solve prompt injection, and its demo
signing (HMAC) is not a multi-party trust system.**

## Assets

- **Host authority**: the agent/host's ability to call tools, touch files,
  spend money, send messages — whatever the tools can do.
- **Tool authority**: scopes a token grants (read vs write vs admin).
- **Data in results**: tool output that may contain secrets, personal
  data, or instructions planted by a third party.
- **Host resources**: memory, CPU, connection/stream slots, tick budget.
- **Integrity of the tool catalogue**: the manifest's claim about which
  tools exist with which scopes and versions.
- **Keys**: token/manifest signing keys. In the demo these are symmetric
  HMAC keys supplied by the caller; there is no real secret in the repo.

## Actors and trust boundaries

```
  user ──► host/agent ──(Synapse connection)──► tool server ──► tool
              ▲                                      │
              │            tool results              │
              └──────────────────────────────────────┘
                     (data, possibly hostile)

  Boundaries crossed:
  1. host → server : CALL frames + capability tokens
  2. server → host : MANIFEST, RESULT_CHUNK / RESULT_END, ERROR
  3. result → model: tool output entering the agent's context
```

- The **tool server may be malicious or compromised**, or may faithfully
  return third-party content (a web page, a file, an email) that is
  hostile. These are different actors with the same delivery channel.
- The **model/agent may be manipulated** by content it reads; it is not a
  reliable security boundary on its own.
- The **host process** (token issuer, result checker, credit granter) is
  the intended enforcement point. Where this document says "Synapse
  blocks X", it almost always means "Synapse gives the host a structured
  place to block X, and the simulation's host does". A host that does not
  check gets no protection from the framing format.

## Threat 1: Prompt injection via tool results

**Attack.** A tool result contains text crafted to make the agent ignore
its instructions, call other tools, exfiltrate data, or escalate scope
("ignore previous instructions and run …"). The payload may come from a
malicious server or from benign retrieval of hostile third-party content.

**What Synapse does.**

- Results arrive as framed, stream-scoped data with a declared tool,
  stream id, and size bounds — not as an undifferentiated text blob
  merged into the conversation. The host can attribute every byte to a
  call it authorised.
- Oversize results and scope-escalation attempts *shaped as protocol
  violations* (result data beyond credit, frames for unknown streams,
  payloads exceeding negotiated maxima) are rejected/countable at the
  framing layer.
- Capability tokens bound the *consequence* of a successful injection:
  even if the model is talked into trying, a call outside the token's
  tool/scopes/expiry/`max_calls` is rejected at verification. Least
  privilege limits blast radius; it does not prevent the attempt.
- The `hostile_results` scenario counts injection payloads blocked vs
  passed, so the claim is measured in the simulation rather than
  asserted.

**What Synapse does not solve.**

- **Semantic injection.** If a result is well-formed, in-scope, and
  within credit, but its *text* persuades the model to do something
  unwise with authority it legitimately holds, no framing format stops
  that. Synapse does not classify content, does not sanitise natural
  language, and does not make tool output trustworthy.
- The modelled baseline "passes through" hostile payloads counted as
  passed; Synapse "blocks" only where a host check exists. Comparing the
  two numbers measures *the host-checking design*, not an intrinsic
  property of binary frames. A real MCP host that checks results could
  block the same payloads; the model simply doesn't.
- Partial (streamed) results add a subtle risk: acting on a chunk before
  `RESULT_END` means acting on data whose full context (including a
  trailing correction or a trailing injection) hasn't arrived.

**Residual risk: high, and mostly out of protocol scope.** Defence is
layered: least-privilege tokens (here), host-side result checking (here,
if implemented), model-level instruction hierarchy, and human approval
for irreversible actions (not here).

## Threat 2: Confused deputy

**Attack.** The host holds broad authority; a less-privileged party (a
tool, a sub-agent, content in a result) tricks the host into exercising
that authority on the attacker's behalf — the classic confused-deputy
pattern. In agent terms: injected content gets the agent to call a
powerful tool the *user* never asked for.

**What Synapse does.**

- Authority is carried **per call, per tool**, in a token with explicit
  scopes, expiry, and `max_calls`, rather than ambiently by the
  connection. A deputy can only exercise what a token it was handed
  allows.
- **Attenuation is monotonic**: delegating to a sub-agent/tool can only
  narrow scopes, shorten expiry, or lower `max_calls`; widening raises an
  error. Delegation therefore cannot accidentally (or maliciously, via a
  buggy attenuate call) amplify authority.
- Tokens are bound to one tool: a token minted for `search` cannot be
  presented to `send_email`, so cross-tool deputy attacks need a token
  for the target tool, which the host must have issued.

**What Synapse does not solve.**

- If the host itself is talked into *issuing* a broad token (because the
  model asked nicely, via injected content), the protocol faithfully
  enforces a bad policy. Token issuance policy — who/what may request
  which scopes, and when a human must approve — is out of scope and is
  where most real confused-deputy defence lives.
- Within granted scopes, argument-level abuse (right tool, right scope,
  malicious arguments — e.g. `read` on the one file that matters) is not
  constrained by scope names alone. Finer-grained constraints (path
  prefixes, amount caps) would need to be token fields; this toy's
  scopes are coarse.

**Residual risk: medium.** The shape is right (explicit, attenuable,
per-tool authority); the policy deciding issuance is unsolved here.

## Threat 3: Token theft and replay

**Attack.** An attacker obtains a token (logs, a compromised tool server,
a result that echoes it back, memory disclosure) and replays it to call
the tool as the host, possibly many times or after the original task
ended.

**What Synapse does.**

- **Expiry tick**: a stolen token dies at its expiry; short expiries
  bound the replay window.
- **`max_calls`**: a token authorises a bounded number of calls, so
  replay is capped even inside the window (assuming the verifier counts
  — counting state is the server's/host's responsibility).
- **Nonce**: distinguishes tokens, giving verifiers a handle for
  revocation lists / single-use enforcement if they implement them.
- **Scope/tool binding**: a stolen token is only good for its one tool
  and scopes, limiting what replay buys.

**What Synapse does not solve.**

- Tokens are **bearer credentials**: no proof-of-possession, no channel
  binding, no binding to a connection or client key. Whoever presents a
  valid token within expiry/`max_calls` is accepted. Theft inside the
  window is replayable, full stop.
- **HMAC symmetry**: verification requires the shared key, and anyone
  with the key can mint tokens, not just verify them. A compromised tool
  server holding the verification key can forge tokens for its tool (and,
  if keys are shared across tools, for others). This is the demo signing
  model's sharpest edge; a real design needs asymmetric signatures.
- No revocation protocol, no key rotation, no secure storage story.
  Demo keys must never be real secrets, and none are hardcoded.

**Residual risk: medium-high in any real deployment of this exact
design;** acceptable only because this is a simulation with demo keys.
Expiry + `max_calls` + narrow scope are mitigations, not a solution.

## Threat 4: Manifest tampering

**Attack.** A server (or a MITM, absent transport security) advertises a
manifest that adds a tool, widens a scope (`read` quietly becomes
`read+write`), or changes a version to trigger a downgrade — and the host
issues tokens based on the lie.

**What Synapse does.**

- Manifests are canonicalised and HMAC-signed; `verify_manifest` fails on
  any change — added tool, widened scope, version change. Tampering is
  detected, not negotiated with.
- The handshake order (verify manifest *before* issuing tokens) means
  authority is never minted from an unverified catalogue, if the host
  follows the spec.
- Schema negotiation refuses cleanly or negotiates down explicitly,
  rather than silently accepting an unexpected version.

**What Synapse does not solve.**

- **Who signed it?** HMAC proves "a holder of the shared key signed
  this", not "the publisher you intended signed this". Without PKI /
  key distribution (out of scope), a malicious server with the demo key
  signs a malicious manifest perfectly validly.
- A *truthful* manifest from a malicious server is still malicious: it
  can accurately advertise a tool whose implementation does something
  else entirely. Signing binds the advertisement, not the behaviour.
- Downgrade within *validly signed* versions (server offers only an old,
  weaker schema) is a policy decision for the host; the protocol makes
  it visible, not impossible.

**Residual risk: medium.** Integrity of the catalogue in transit: solved
given key secrecy. Authenticity of the publisher and honesty of the
implementation: not solved.

## Threat 5: Sandbox attestation forgery

**Attack.** A server claims a strong sandbox level ("VM-isolated") in its
manifest while actually running unsandboxed, and the host grants broader
scopes in reliance on the claim.

**What Synapse does.**

- The attestation claim is a defined field with defined values, so hosts
  can log it, compare it, and make policy over it consistently instead
  of parsing free text.
- The spec states plainly that the claim is **data, not proof**, so a
  host that treats it as evidence is violating the spec, not following
  it.

**What Synapse does not solve.**

- **Everything else.** There is no hardware quote, no measured boot, no
  third-party attester, no binding between the claim, the connection,
  and the code actually running. A forged claim is indistinguishable
  from a genuine one at this layer. This is the weakest part of the
  design and is labelled as such wherever it appears.

**Residual risk: high if relied upon; low if treated as the unverified
hint it is.** Real remote attestation is future work, not a feature.

## Threat 6: Resource exhaustion

**Attack.** A hostile or buggy server/host exhausts the peer: oversize
frames, endless result chunks, thousands of multiplexed streams, credit
violations, slow-loris partial frames, or calls that never end.

**What Synapse does.**

- **Oversize/truncated/unknown frames are rejected from the length
  prefix**, before payload buffering, bounding per-frame memory.
- **Credit-based backpressure** bounds in-flight result data per stream:
  a producer cannot force the host to buffer beyond granted credit, and
  sending beyond credit is a cancellable protocol violation.
- **`CANCEL`** lets the host abandon streams; late chunks for cancelled
  streams are discarded.
- **`max_calls` and expiry** bound total authorised work per token.
- Multiplexing is per-stream accountable: one stream's flood is
  attributable and cancellable without tearing down the connection.

**What Synapse does not solve.**

- Aggregate limits: many streams × per-stream credit can still sum to
  exhaustion. Per-connection stream caps, total-credit caps, and CPU
  budgets are deployment policy, not fixed by this toy.
- Server-side exhaustion by a hostile host (call floods within token
  limits, expensive arguments) is only bounded by token limits the host
  itself issued — self-restraint is not a defence.
- Timing/slow-loris behaviour is modelled in ticks, not measured on a
  real network; real socket-level exhaustion is out of scope.
- No compression is specified, so decompression bombs are absent by
  omission, not by defence; adding compression later reopens that class.

**Residual risk: medium.** The per-stream bounds are real; aggregate and
CPU bounds are policy the protocol enables but does not set.

## Threat 7: Downgrade and version skew

**Attack.** A peer forces negotiation to an older schema version with
weaker properties (e.g. one predating a token field), then exploits the
weaker rules.

**What Synapse does.** Negotiation is explicit in `HELLO`/`HELLO_ACK`;
the host may refuse rather than negotiate below a version that drops a
required security property, and refusal is clean (no partial state). The
`version_skew` scenario measures negotiate-down/refuse behaviour against
the modelled baseline's call failures.

**What it does not solve.** If the host's policy permits the weaker
version, the protocol complies. Version *policy* (minimum acceptable
version per tool/scope) is the host's job.

## Summary: does / does not solve

| Threat                    | Synapse helps by…                              | Still unsolved |
|---------------------------|------------------------------------------------|----------------|
| Prompt injection (results)| Attribution, size/credit bounds, token blast-radius limits, counted blocked/passed | Semantic persuasion of the model; content trust |
| Confused deputy           | Per-tool, per-call, monotonically attenuable authority | Token-issuance policy; argument-level abuse |
| Token theft / replay      | Expiry, `max_calls`, nonce, tool/scope binding | Bearer replay in-window; HMAC verifier-can-forge; revocation |
| Manifest tampering        | Canonicalisation + signature; verify-before-issue | Publisher authenticity (no PKI); honest-manifest malicious behaviour |
| Attestation forgery       | Defined claim field; spec says "not proof"     | Any actual proof — claim is forgeable data |
| Resource exhaustion       | Length-prefix rejection, per-stream credit, `CANCEL`, token work bounds | Aggregate/CPU limits; real-network behaviour |
| Downgrade / version skew  | Explicit negotiation, clean refusal            | Host version policy |

The pattern to notice: Synapse's contributions are *structural* —
authority is explicit and narrowable, data is framed and bounded,
catalogues are integrity-checked, flow is credit-limited. Every
*semantic* problem (is this content trustworthy? should this token have
been issued? is this server really sandboxed?) remains exactly where it
was: with the host, the model, and the human. A protocol that claimed
otherwise would be lying, and this one is trying not to.

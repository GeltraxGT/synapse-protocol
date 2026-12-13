# Why Not Replace MCP Yet?

> Research toy / simulation. The baseline in this repository (`mcp_model`)
> is a *modelled* MCP-style JSON-RPC baseline, **not a measurement of any
> real MCP implementation**. Even if every number in `bench/results.json`
> favoured Synapse, this document argues why that would not justify
> replacing MCP now. Especially then.

Synapse explores a design space: binary framing, per-tool attenuable
capability tokens, streaming partial results, multiplexing, credit
backpressure, signed manifests, attestation claims (see `SPEC.md`). Some
of those ideas may even be good. "Good ideas in a simulation" and "a
protocol the ecosystem should migrate to" are separated by years of work
and by forces that have nothing to do with bytes per call.

## 1. Ecosystem and network effects dominate protocol elegance

A tool protocol's value is mostly *the tools and hosts that already speak
it*, not its framing format.

- MCP has an installed base: hosts, servers, SDKs in multiple languages,
  registries/directories of tools, tutorials, Stack Overflow answers,
  and — most importantly — people who already know how to debug it.
- Every new tool author chooses the protocol with the most hosts; every
  new host chooses the protocol with the most tools. That feedback loop
  is the moat. A challenger doesn't need to be better; it needs to be
  *so much* better that both sides move at once, which almost never
  happens on framing efficiency alone.
- Synapse has: one Python simulation, zero independent implementations,
  zero real tools, zero hosts. The network-effect gap is not a gap; it
  is the whole field.

History is unkind to technically-sweeter replacements for entrenched
"good enough" protocols. The burden of proof is not "is Synapse better
in a benchmark?" but "is it better by enough to repay an ecosystem-wide
migration?" — a much higher bar, and one a simulation cannot clear.

## 2. The installed base is real code, not a spec shape

- Real MCP deployments include transports, auth integrations, error
  handling, observability, and operational runbooks built up over real
  incidents. None of that is in `mcp_model`, and none of it transfers
  for free.
- Our modelled baseline deliberately strips MCP down to spec shapes
  (initialize, tools/list, JSON-RPC request/response, no streaming, no
  per-tool tokens) so the simulation is tractable. Beating the model
  says nothing about beating the deployed reality, which has had many
  engineers sanding its rough edges. **Any claim of the form "Synapse
  beats MCP" based on this repo would be false**, and the measurement
  rules in `SPEC.md` §14 exist to prevent it.

## 3. Tooling and debuggability: JSON text is a feature

- JSON-RPC over text can be read in a log file, typed by hand into a
  test harness, diffed in a code review, captured with generic HTTP
  tooling, and understood by every developer on day one. That is an
  enormous, compounding operational advantage.
- Binary framing (Synapse's bet) needs bespoke decoders, inspectors,
  fuzzers, and Wireshark-style dissectors before it is even *debuggable*,
  let alone pleasant. None of that tooling exists for Synapse; building
  it is person-years of unglamorous work that benchmarks don't measure.
- The simulation counts bytes, round trips, and ticks. It does not count
  "engineer-hours spent staring at a hex dump at 2 a.m." — where binary
  protocols reliably lose. `SPEC.md` lists this as an honest limit;
  here it is a migration argument.

## 4. Migration cost is measured in years

Even with a finished, reviewed Synapse specification (which this is
not — the wire format isn't frozen, see `SPEC.md` §13), migration means:

- **Dual-stack period**: hosts and servers speak both protocols for
  years, doubling test matrices, security review surface, and bug
  classes (including downgrade attacks between the two — see
  `THREAT_MODEL.md`).
- **SDKs per language**, each needing framing, token, manifest, credit,
  and streaming implementations that interoperate byte-for-byte.
- **Security re-review**: capability tokens, attenuation, manifest
  signing, and attestation are new attack surface. The demo design uses
  symmetric HMAC (verifier can forge) and unverifiable attestation
  claims; a real version needs asymmetric signatures, key distribution,
  revocation, and real attestation — each a design project of its own.
- **Re-training and re-documentation** for every tool author, plus
  registry/tooling updates.
- **Long tail**: abandoned-but-used tools never migrate; gateways and
  bridges become permanent infrastructure with their own failure modes.

Realistically: years from "spec frozen and reviewed" to "default choice
for new tools", and longer to displace the incumbent — *if* the
advantage survives contact with real workloads, which simulations
routinely overstate.

## 5. Standardisation and governance don't exist here

- MCP has a specification process, maintainers, and a community that
  argues about changes in public. Synapse has one repository and a
  document that explicitly says "not IETF, no review, no interop claim".
- A protocol that carries authority (tokens, scopes, manifests) needs
  *more* review than a data format, not less: the threat model
  (`THREAT_MODEL.md`) lists residual risks (bearer-token replay,
  HMAC verifier-can-forge, attestation forgery, semantic prompt
  injection) that are acceptable in a toy and disqualifying in a
  standard until addressed.
- Without governance, "Synapse" would fork per implementation within a
  year, recreating the fragmentation a standard exists to prevent.

## 6. MCP is a moving target

- The incumbent evolves: streaming, auth, and richer result types are
  exactly the pressures any successful tool protocol faces, and an
  ecosystem with real users feels them first. Several Synapse ideas
  (streaming partial results, scoped authorisation) could arrive *inside*
  MCP incrementally, capturing most of the benefit at a fraction of the
  migration cost.
- Incremental adoption inside the incumbent beats rip-and-replace for
  almost every stakeholder, almost every time. The realistic path for
  good ideas here is as proposals/extensions to the existing ecosystem,
  or as a gateway/dual-stack experiment — not as a flag day.

## 7. What would have to be true to revisit this

Replacing MCP becomes a serious conversation only when most of these
hold — none do today:

1. A frozen, independently implemented wire format with interop tests
   between implementations by different authors.
2. Asymmetric token/manifest signatures with a credible key-distribution
   and revocation story; attestation that is proof, not a claim field.
3. Measurements against **real MCP implementations on real workloads**
   (not a modelled baseline), showing wins large enough to repay
   migration — including debuggability/operational costs, not just
   bytes and round trips.
4. Tooling parity: inspectors, fuzzers, SDKs in the languages tool
   authors actually use.
5. A governance/standardisation home and a security review by people
   who did not write the design.
6. Evidence that the incumbent cannot absorb the wins incrementally.

## 8. So why build Synapse at all?

Because a simulation is a cheap way to learn which ideas carry weight:

- Do capability tokens + attenuation change the confused-deputy shape
  enough to be worth their complexity? (`THREAT_MODEL.md` argues: the
  shape helps, issuance policy is the hard part.)
- How much do binary framing + multiplexing + streaming actually save on
  many-small-calls workloads, and what do security checks cost back?
  (`bench/` measures this against the model, losses included.)
- Where does the design honestly lose? (Debuggability, key management,
  attestation theatre, ecosystem gravity — this document.)

Those are research questions with useful answers regardless of whether
"Synapse" ever exists outside this repo. The failure mode to avoid is
mistaking a tidy simulation win over a modelled baseline for a mandate
to replace a living ecosystem. MCP stays; Synapse is the argument,
measured as honestly as we can make it, for which of its ideas deserve
to be stolen.

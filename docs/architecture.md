# StarNet architecture

## Scope and invariants

StarNet is a single-host, deterministic satellite–terrestrial 5G experiment platform. Containerlab and Docker create logical nodes; Linux namespaces/veth provide connectivity; the controller applies `tc/netem` link properties and atomically replaces routes derived with Dijkstra. The scenario and compiled trace are experiment inputs of record.

Version 1 keeps one stable UPF anchor. It does not claim active, lossless UPF migration or TEID preservation. Wireless handover and core migration are separate experiments: OCUDU+srsUE+ZMQ validates the radio chain, while Open5GS Xn/N2 tests validate cross-gNB/AMF context recovery. UERANSIM remains a fast access/regression tool.

## Components

- **Scenario compiler:** validates YAML/JSON, applies semantic checks, fixes event ordering, and emits a content-hashed, tick-based topology trace.
- **Topology adapter:** emits Containerlab Linux-node topology. Runtime adapters will create NF containers inside the corresponding logical node namespaces.
- **Runtime controller/SNCMF:** follows the trace, applies link state, computes shortest paths, stages route tables, then swaps them atomically.
- **NF state agent:** sits beside controlled Open5GS AMF/SMF instances. Local cache is preferred; completed transactions synchronize asynchronously; migration invokes a forced synchronization barrier.
- **UDSF:** etcd on the logical GEO node, using revisions, transactions, compare-and-swap, leases, and watches.
- **Observability:** structured redacted logs, Prometheus metrics, Grafana dashboards, and an immutable experiment report.

The paper's useful architectural ideas are retained: LEO-hosted lightweight NFs, GEO-hosted orchestration/UDSF, processing/state separation, and local-plus-remote context caching. The implementation strengthens ownership with etcd lease epochs and explicit revisions, and deliberately narrows v1 to a stable UPF.

## Deterministic execution

Files under `scenarios/` are validated against `schemas/scenario.schema.json` plus referential and time-range checks. Compilation canonicalizes the document for SHA-256 provenance. Frames occur at every clock tick and exact event time; same-time events retain source order. Each frame carries desired and effective link state, so a failed endpoint forces its incident links down without losing configured link intent.

Trajectory declarations accept TLE/SGP4 or STK CSV sources. Phase 1 preserves those declarations; trajectory sampling and line-of-sight-driven link synthesis are phase 2 runtime/compiler adapters.

## Portable state and ownership

Every record follows `schemas/state-envelope.schema.json` and contains:

```text
schema_version, context_key, nf_type, revision, owner_instance,
lease_epoch, updated_at, payload
```

Payload evolution covers SUPI/GUTI aliases and registration state, NAS security context/counters, TAI/serving cell/slice, PDU session/DNN/UE IP, stable UPF and PFCP identifiers, QoS, and remaining timer durations. Native pointers, sockets, callbacks, process addresses, and implicit timer objects are never serialized.

Migration is a state machine with one legal order:

1. Start the target instance.
2. Fetch and restore an explicit revision.
3. Acquire the owner lease using CAS and a monotonically increasing lease epoch.
4. Pass health checks and register with NRF.
5. Switch subsequent signaling.
6. Drain the source.

The source may serve until ownership transfer but may not renew or write after observing a newer epoch. The target cannot serve before lease acquisition. This prevents dual-primary operation; failed migration releases or expires the target lease before retry.

## Security and privacy

Logs use opaque run, context, and correlation identifiers. They must not include keys, authentication vectors, NAS material, raw SUPI/GUTI, or plaintext subscriber identifiers. API inputs are schema-checked; live host mutation is unavailable in phase 1. Runtime commands will use argument arrays and constrained adapters rather than arbitrary shell text from scenarios.

## REST surface

- `POST /v1/runs` validates and compiles a dry-run.
- `GET /v1/runs/{id}` returns status and artifact locations.
- `POST /v1/runs/{id}/actions` records a typed runtime action request.
- `GET /v1/runs/{id}/events` returns ordered run events.

Phase 1 stores API run records in memory. Persistent run metadata and authenticated access arrive before multi-user use.

## Phase 2 network runtime

The compiler assigns sorted links consecutive `10.200.0.0/30` networks and
sorted nodes consecutive `10.255.0.0/32` loopbacks. The same interface map
drives both Containerlab output and runtime commands. Every trace frame has a
corresponding route plan calculated with link delay as its weight; equal-cost
paths resolve lexicographically.

The runtime changes only Containerlab namespaces. It shapes each endpoint's
egress with `netem`, stages routes in inactive table 100 or 101, and switches
one policy rule per node. A failed switch restores already-switched nodes.
Node failure is modeled by disabling incident data interfaces, leaving Docker's
management path available for deterministic recovery. The command adapter
accepts fixed argument arrays and validated identifiers, never scenario-provided
shell text.

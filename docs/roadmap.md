# Roadmap

## Phase 1 — deterministic control plane skeleton (complete)

Scenario/schema validation, deterministic traces, Containerlab generation, CLI/API dry runs, state-envelope contract, pinned versions, examples, and regression tests are complete.

## Phase 2A — four-node network-control slice (complete)

Implemented in version 0.2:

- deterministic /30 link and /32 loopback allocation;
- delay-weighted Dijkstra routes with deterministic tie breaking;
- staged dual-table route switching and rollback;
- constrained Containerlab, link-state, and `tc/netem` runtime;
- real-time ICMP workload scheduling and LEO failure/recovery;
- structured events, Prometheus exposition, JSON reports, and assertions;
- reviewed fixed-version host installation and runtime-image scripts.

The live exit gate passed on Ubuntu 24.04: all assertions succeeded, route convergence remained below one second, RTT increased after the scheduled delay change, and connectivity recovered after the LEO failure.

## Phase 2B — 5GC access smoke test

- Build controlled Open5GS 2.8.0 and UERANSIM 3.3.0 images.
- Replace logical UE/gNB/core roles with a real registration and PDU-session path.
- Retain the ground UPF anchor and route the user plane to the logical data network.
- Measure registration/session establishment, success, RTT, and byte-hops.
- Add a repeatable smoke scenario and failure diagnostics.

## Phase 3 — state externalization and AMF migration

- Deploy etcd 3.5 on GEO and define key layout, compaction, leases, CAS, and watches.
- Patch the controlled Open5GS branch with explicit AMF/SMF state codecs and local agents.
- Test cache behavior, sync barriers, stale-writer rejection, lease expiry, revision restore, and the six-step migration protocol.
- Measure state-fetch and migration-recovery time while retaining the stable ground UPF.

## Phase 4 — mobility and orbital inputs

- Import and sample TLE/SGP4 and STK CSV trajectories.
- Generate visibility/link transitions and feed them into route reconciliation.
- Run OCUDU+srsUE+ZMQ radio handover separately from Open5GS Xn/N2 recovery.
- Compare deployment policies using delay, byte-hops, reliability, and cost.

## Deferred beyond v1

Active UPF/TEID-preserving migration, Kubernetes, CRIU, a custom web frontend, and multi-host orchestration remain out of scope.

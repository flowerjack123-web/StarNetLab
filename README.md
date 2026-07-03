# StarNet

Single-host satellite–terrestrial 5G experiment controller. Version 0.2 compiles deterministic scenarios and can execute a real four-node Containerlab data-plane experiment with scheduled `tc/netem`, Dijkstra routes, failure/recovery, ICMP measurements, Prometheus metrics, and a JSON report.

This release proves the network-control substrate. The UE/gNB/core labels are logical roles; Open5GS and UERANSIM are not connected yet.

## Activate the project

```bash
cd /home/flowerjack/starNet
source ~/anaconda3/etc/profile.d/conda.sh
conda activate starnet
```

The read-only host audit is:

```bash
bash scripts/check-host.sh
starnet doctor
```

The current VM has passed the complete host audit, including Docker, Containerlab, SCTP socket creation, TUN, the locked runtime image, and Docker-group access.

## Validate, compile, and test

```bash
starnet validate scenarios/minimal-4node.yaml
starnet validate scenarios/reference-10node.yaml
starnet compile scenarios/minimal-4node.yaml --output generated/compiled/minimal-4node
starnet run scenarios/minimal-4node.yaml --dry-run --output generated/runs/minimal-4node-dry
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest -q
```

Compilation writes `trace.json`, `topology.clab.yaml`, `address-plan.json`, and `route-plan.json`. Identical input produces identical plans.

## Install the live-runtime prerequisites

First review the script. It changes system packages, configures Docker's official repository, enables the Docker daemon, loads SCTP, and adds the login user to the root-equivalent `docker` group.

```bash
sed -n '1,260p' scripts/install-phase2-ubuntu.sh
bash scripts/install-phase2-ubuntu.sh
```

The script refuses to substitute versions if a version in `versions.lock.yaml` is unavailable. After it succeeds, log out of Ubuntu completely and log back in, then run:

```bash
cd /home/flowerjack/starNet
source ~/anaconda3/etc/profile.d/conda.sh
conda activate starnet
bash scripts/build-runtime-image.sh
starnet doctor
```

## Run the real four-node experiment

```bash
starnet run scenarios/minimal-4node.yaml --live \
  --output generated/runs/minimal-4node-live
```

During the ten-second run, Prometheus text metrics are available at `http://127.0.0.1:9108/metrics`. Use `--metrics-port` to change the port and `--keep-lab` to retain containers for diagnosis. Without `--keep-lab`, the lab is destroyed even if execution fails.

Outputs include:

- `events.jsonl`: ordered structured runtime events;
- `report.json`: RTT, success rate, byte-hops, convergence/recovery time, and assertion results;
- deterministic compile artifacts used by the run.

Exit status is 0 for success, 2 for configuration/readiness errors, 3 for runtime failure, and 4 when the run completed but a required assertion failed.

## REST API

The REST API remains deliberately non-privileged in this phase:

```bash
uvicorn starnet.api:app --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080/docs`. It validates and compiles dry runs but does not expose Docker or host-network mutation.

## Layout

```text
containers/node/         pinned logical-node runtime image
schemas/                 scenario and portable-state contracts
scenarios/               reference and regression scenarios
src/starnet/             compiler, routing, runtime, CLI, and REST API
tests/                   unit and simulated-runtime tests
scripts/                 read-only audit and reviewed installation helpers
docs/                    architecture and roadmap
generated/               disposable compiler and experiment output
```

See [architecture](docs/architecture.md) and [roadmap](docs/roadmap.md).

#!/usr/bin/env bash
set -euo pipefail

docker build --network=host --pull=false -t starnet-node:0.2.0 containers/node
docker image inspect starnet-node:0.2.0 --format '{{.Id}}'

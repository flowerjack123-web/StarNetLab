#!/usr/bin/env bash
set -euo pipefail

# REVIEW BEFORE RUNNING: this script uses sudo and changes system packages.
# It deliberately does not configure Docker daemon, load kernel modules, or alter networking.
sudo apt-get update
sudo apt-get install -y \
  ca-certificates curl git jq \
  python3-venv python3-pip \
  build-essential cmake ninja-build pkg-config \
  golang-go lksctp-tools libsctp-dev

cat <<'EOF'
Base packages installed.
Docker Engine/Compose and Containerlab must be installed from their official repositories,
then their versions checked against versions.lock.yaml. Do not curl-to-shell unattended.
EOF

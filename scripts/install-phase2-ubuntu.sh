#!/usr/bin/env bash
set -euo pipefail

# REVIEW BEFORE RUNNING.
# This script uses sudo, adds Docker's official apt repository, enables the
# Docker daemon, loads SCTP, installs Containerlab, and adds the invoking user
# to the docker group. Membership in that group is equivalent to root access.
DOCKER_VERSION="28.2.2"
COMPOSE_VERSION="2.36.2"
CONTAINERLAB_VERSION="0.68.0"

if [[ "${EUID}" -eq 0 ]]; then
  echo "Run as your normal login user; the script invokes sudo where required." >&2
  exit 2
fi

sudo apt-get update
sudo apt-get install -y \
  ca-certificates curl git jq iproute2 \
  build-essential cmake ninja-build pkg-config golang-go \
  lksctp-tools libsctp-dev

sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /tmp/docker.asc
sudo install -m 0644 /tmp/docker.asc /etc/apt/keyrings/docker.asc
architecture="$(dpkg --print-architecture)"
codename="$(. /etc/os-release && echo "$VERSION_CODENAME")"
echo "deb [arch=${architecture} signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${codename} stable" |
  sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
sudo apt-get update

engine_package="$(apt-cache madison docker-ce | awk -v version="${DOCKER_VERSION}" '$3 ~ ("5:" version "-") {print $3; exit}')"
cli_package="$(apt-cache madison docker-ce-cli | awk -v version="${DOCKER_VERSION}" '$3 ~ ("5:" version "-") {print $3; exit}')"
compose_package="$(apt-cache madison docker-compose-plugin | awk -v version="${COMPOSE_VERSION}" '$3 ~ ("^" version "-") {print $3; exit}')"
if [[ -z "${engine_package}" || -z "${cli_package}" || -z "${compose_package}" ]]; then
  echo "A locked Docker/Compose version is unavailable; refusing to install a different version." >&2
  echo "Required: Docker ${DOCKER_VERSION}, Compose ${COMPOSE_VERSION}" >&2
  exit 3
fi
sudo apt-get install -y \
  "docker-ce=${engine_package}" "docker-ce-cli=${cli_package}" \
  containerd.io docker-buildx-plugin "docker-compose-plugin=${compose_package}"
sudo systemctl enable --now docker

deb="/tmp/containerlab_${CONTAINERLAB_VERSION}_linux_amd64.deb"
checksums="/tmp/containerlab_${CONTAINERLAB_VERSION}_checksums.txt"
base="https://github.com/srl-labs/containerlab/releases/download/v${CONTAINERLAB_VERSION}"
curl -fL "${base}/containerlab_${CONTAINERLAB_VERSION}_linux_amd64.deb" -o "${deb}"
curl -fL "${base}/checksums.txt" -o "${checksums}"
expected="$(awk -v file="$(basename "${deb}")" '$2 == file {print $1}' "${checksums}")"
actual="$(sha256sum "${deb}" | awk '{print $1}')"
if [[ -z "${expected}" || "${expected}" != "${actual}" ]]; then
  echo "Containerlab checksum verification failed; refusing installation." >&2
  exit 4
fi
sudo dpkg -i "${deb}"
sudo modprobe sctp
sudo usermod -aG docker "${USER}"

echo
echo "Installation complete. Log out of Ubuntu completely and log back in."
echo "Then activate Conda and run:"
echo "  starnet doctor"
echo "  bash scripts/build-runtime-image.sh"

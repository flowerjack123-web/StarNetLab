#!/usr/bin/env bash
set -u

echo "== OS/kernel =="
uname -a
sed -n '1,12p' /etc/os-release
echo "== Resources =="
lscpu | sed -n '1,30p'
free -h
df -h .
echo "== Kernel networking =="
test -c /dev/net/tun && ls -l /dev/net/tun || echo "TUN: missing"
grep -qi sctp /proc/net/protocols 2>/dev/null && echo "SCTP: available" || echo "SCTP: not currently visible"
sysctl net.ipv4.ip_forward 2>/dev/null || true
echo "== Tools =="
for command in git docker containerlab tc ip python3 pip3 go gcc g++ make cmake; do
  if command -v "$command" >/dev/null 2>&1; then
    printf '%-14s %s\n' "$command" "$(command -v "$command")"
  else
    printf '%-14s missing\n' "$command"
  fi
done
echo "== Runtime readiness =="
if command -v docker >/dev/null 2>&1; then
  docker --version
  docker compose version 2>&1 || true
  docker info --format 'daemon={{.ServerVersion}}' 2>&1 || true
  id -nG | tr ' ' '\n' | grep -qx docker &&
    echo "docker group: active (root-equivalent)" ||
    echo "docker group: not active"
fi
if command -v containerlab >/dev/null 2>&1; then
  containerlab version
fi

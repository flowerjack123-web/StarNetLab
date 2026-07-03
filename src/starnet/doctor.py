from __future__ import annotations

import grp
import os
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Any


def audit_host() -> dict[str, Any]:
    checks = [
        _tool("docker"),
        _docker_compose(),
        _tool("containerlab"),
        _tool("tc"),
        _docker_daemon(),
        _runtime_image(),
        _docker_group(),
        _tun(),
        _sctp(),
    ]
    return {"ready": all(item["ok"] for item in checks), "checks": checks}


def _tool(name: str) -> dict[str, Any]:
    path = shutil.which(name)
    return {"name": name, "ok": path is not None, "detail": path or "missing"}


def _docker_compose() -> dict[str, Any]:
    if not shutil.which("docker"):
        return {"name": "docker_compose", "ok": False, "detail": "docker missing"}
    result = _run(["docker", "compose", "version"])
    return {"name": "docker_compose", "ok": result.returncode == 0, "detail": _detail(result)}


def _docker_daemon() -> dict[str, Any]:
    if not shutil.which("docker"):
        return {"name": "docker_daemon", "ok": False, "detail": "docker missing"}
    result = _run(["docker", "info", "--format", "{{.ServerVersion}}"])
    return {"name": "docker_daemon", "ok": result.returncode == 0, "detail": _detail(result)}


def _runtime_image() -> dict[str, Any]:
    if not shutil.which("docker"):
        return {"name": "runtime_image", "ok": False, "detail": "docker missing"}
    result = _run([
        "docker", "image", "inspect", "starnet-node:0.2.0", "--format", "{{.Id}}"
    ])
    return {"name": "runtime_image", "ok": result.returncode == 0, "detail": _detail(result)}


def _docker_group() -> dict[str, Any]:
    groups = {grp.getgrgid(group_id).gr_name for group_id in os.getgroups()}
    groups.add(grp.getgrgid(os.getgid()).gr_name)
    ok = "docker" in groups
    return {"name": "docker_group", "ok": ok, "detail": "active" if ok else "not active; log out and back in"}


def _tun() -> dict[str, Any]:
    path = Path("/dev/net/tun")
    return {"name": "tun", "ok": path.exists(), "detail": str(path) if path.exists() else "missing"}


def _sctp() -> dict[str, Any]:
    try:
        test_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_SCTP)
        test_socket.close()
    except OSError as error:
        return {"name": "sctp", "ok": False, "detail": str(error)}
    return {"name": "sctp", "ok": True, "detail": "socket creation succeeded"}


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, text=True, capture_output=True, timeout=10, check=False)


def _detail(result: subprocess.CompletedProcess[str]) -> str:
    return (result.stdout.strip() or result.stderr.strip() or f"exit {result.returncode}")[:500]

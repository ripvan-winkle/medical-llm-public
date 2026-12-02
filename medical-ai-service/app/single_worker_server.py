"""Protected RAG launcher with one kernel-locked worker."""

from __future__ import annotations

import os
from ipaddress import IPv4Address, IPv4Network
import stat
import tempfile
from types import ModuleType

fcntl: ModuleType | None
try:
    import fcntl as _fcntl
except ImportError:  # Unsupported platforms remain closed.
    fcntl = None
else:
    fcntl = _fcntl

_FD_ENV = "MEDICAL_RAG_LOCK_FD"
_PROXY_RANGES = tuple(IPv4Network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def lock_path() -> str:
    directory = os.environ.get("MEDICAL_RAG_LOCK_DIR") or tempfile.gettempdir()
    return os.path.join(directory, f"medical-llm-rag-{os.getuid()}.lock")


def single_worker_guard() -> bool:
    if fcntl is None:
        return False
    try:
        fd = int(os.environ.get(_FD_ENV, ""))
        info = os.fstat(fd)
        path_info = os.stat(lock_path(), follow_symlinks=False)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or (info.st_dev, info.st_ino) != (path_info.st_dev, path_info.st_ino)
            or os.environ.get("WEB_CONCURRENCY") != "1"):
            return False
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except (OSError, ValueError):
        return False


def main() -> None:
    import uvicorn

    if fcntl is None:
        raise RuntimeError("protected RAG launcher is unsupported on this platform")
    fd = os.open(lock_path(), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise RuntimeError("invalid protected RAG lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.set_inheritable(fd, True)
        os.environ[_FD_ENV] = str(fd)
        os.environ["WEB_CONCURRENCY"] = "1"
        port = int(os.environ.get("MEDICAL_LOCAL_PORT", "8000"))
        if not 1 <= port <= 65535:
            raise ValueError("invalid local port")
        host = IPv4Address(os.environ.get("MEDICAL_RAG_BIND_HOST", "127.0.0.1"))
        if not (host == IPv4Address("127.0.0.1") or any(host in network for network in _PROXY_RANGES)):
            raise ValueError("protected RAG bind host must be loopback or a private IPv4 address")
        uvicorn.run("main:app", host=str(host), port=port, workers=1)
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()

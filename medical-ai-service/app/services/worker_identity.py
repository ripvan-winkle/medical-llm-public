from __future__ import annotations

import hashlib
import os
import platform
import re
import socket
import subprocess
from pathlib import Path


def _node_identity() -> str | None:
    system = platform.system()
    try:
        if system == 'Darwin':
            result = subprocess.run(['/usr/sbin/ioreg', '-rd1', '-c', 'IOPlatformExpertDevice'],
                                    capture_output=True, text=True, timeout=3, check=True)
            match = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', result.stdout)
            machine_id = match.group(1) if match else ''
        elif system == 'Linux':
            machine_id = Path('/etc/machine-id').read_text().strip()
        else:
            return None
        if not machine_id:
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        namespace = os.readlink('/proc/self/ns/pid')
    except OSError:
        namespace = 'host'
    raw = f'{socket.gethostname()}:{machine_id}:{namespace}'
    return hashlib.sha256(raw.encode()).hexdigest()


NODE_ID = _node_identity()


def owner_is_dead(node: str | None, pid: int | None) -> bool:
    if NODE_ID is None or node != NODE_ID or not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except (PermissionError, OSError):
        return False
    return False

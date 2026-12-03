"""Subprocess sandbox for user-submitted scripts.

Hardening layers vs. a plain ``create_subprocess_exec``:

* **Scrubbed environment** — only a minimal allowlist is forwarded to the child,
  so ambient secrets (``SHARED_SECRET_KEY``, DB URLs, cloud creds) are not
  leaked into the script's ``os.environ``.
* **POSIX rlimits** — CPU, address space, single-file size, and fd count are
  capped via ``preexec_fn`` on Linux/macOS. Process count is intentionally
  uncapped: scripts are author-trusted and the CPU/memory/wall-clock caps
  already bound runaway forks.
* **New session** — ``start_new_session=True`` puts the child in its own
  process group so a timeout kills grandchildren too, not just the direct child.

What this *doesn't* cover yet: network isolation and filesystem isolation
beyond process rlimits. Those need container-level policy (Railway/k8s
NetworkPolicy) or ``unshare``/``bwrap``, and are tracked separately.

Budget sized for batches up to ~300 files / ~100 MB total input.
"""
from __future__ import annotations

import asyncio
import os
import signal
import sys
from typing import Tuple

try:
    import resource  # POSIX only
except ImportError:  # pragma: no cover — Windows dev boxes
    resource = None  # type: ignore[assignment]

SAFE_PATH = "/app/venv/bin:/usr/local/bin:/usr/bin:/bin"

# Per-invocation caps. Tune together — raising memory without raising CPU just
# trades OOM kills for timeouts.
CPU_SECONDS = 300
ADDRESS_SPACE_BYTES = 4 * 1024 ** 3          # 4 GiB — fitz/cryptography native libs need mmap headroom
FILE_SIZE_BYTES = 500 * 1024 ** 2            # 500 MiB — single output file / zip
OPEN_FILES = 1024                            # comfortably above 300 concurrent handles
WALL_CLOCK_TIMEOUT_SECONDS = 300.0           # matches CPU budget


def _apply_rlimits() -> None:
    """Runs in the forked child before exec. Keep it minimal and signal-safe."""
    if resource is None:
        return
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_SPACE_BYTES, ADDRESS_SPACE_BYTES))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_SIZE_BYTES, FILE_SIZE_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (OPEN_FILES, OPEN_FILES))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def build_child_env(input_dir: str, output_dir: str, home: str, extra: dict | None = None) -> dict:
    env = {
        "PATH": SAFE_PATH,
        "HOME": home,
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "INPUT_DIR": input_dir,
        "OUTPUT_DIR": output_dir,
        "TMPDIR": os.path.join(home, "tmp"),
    }
    if extra:
        env.update(extra)
    return env


async def run_user_script(
    script_path: str,
    cwd: str,
    input_dir: str,
    output_dir: str,
    timeout_seconds: float = WALL_CLOCK_TIMEOUT_SECONDS,
    extra_env: dict | None = None,
) -> Tuple[int, bytes, bytes]:
    """Run a user script with a scrubbed env, rlimits, and its own process group.

    Raises :class:`asyncio.TimeoutError` if the script exceeds ``timeout_seconds``;
    the entire process group is killed before the exception propagates.
    """
    os.makedirs(os.path.join(cwd, "tmp"), exist_ok=True)

    kwargs: dict = {
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.PIPE,
        "env": build_child_env(input_dir, output_dir, cwd, extra_env),
        "cwd": cwd,
    }
    if sys.platform != "win32":
        kwargs["preexec_fn"] = _apply_rlimits
        kwargs["start_new_session"] = True

    proc = await asyncio.create_subprocess_exec(sys.executable, script_path, **kwargs)

    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
    except asyncio.TimeoutError:
        if sys.platform != "win32" and proc.pid is not None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            proc.kill()
        raise

    return proc.returncode or 0, stdout or b"", stderr or b""

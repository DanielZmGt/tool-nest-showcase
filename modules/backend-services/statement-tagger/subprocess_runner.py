import asyncio
import os
from fastapi import HTTPException

# Allowlist-based environment forwarded to every tool subprocess.
# Secrets are stripped by omission — only what the scripts actually need
# is included. PATH is taken from the parent so the venv Python and system
# binaries are still reachable without hardcoding deployment-specific paths.
_SCRUBBED_BASE_ENV: dict[str, str] = {
    "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
    "LANG": os.environ.get("LANG", "C.UTF-8"),
    "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
    "PYTHONUNBUFFERED": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
}


async def run_subprocess(cmd: list, timeout: int = 300, env: dict | None = None):
    """Run a subprocess asynchronously; return (returncode, stdout, stderr).

    Always uses a scrubbed environment (no secret leakage).
    Pass ``env`` to merge additional session-specific variables on top.
    """
    child_env = {**_SCRUBBED_BASE_ENV, **(env or {})}
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=child_env,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return proc.returncode, stdout.decode(), stderr.decode()
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise HTTPException(status_code=408, detail="Processing timed out")

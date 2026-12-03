"""Sandbox behavior tests.

Covers the portable guarantees (env scrubbing, limit constants, timeout kills
grandchildren) without requiring container-level isolation. Tests that need
``resource``/``os.killpg`` are skipped on Windows dev boxes.
"""
import asyncio
import os
import sys
import textwrap

import pytest

import sandbox


def test_child_env_is_scrubbed(monkeypatch):
    monkeypatch.setenv("SHARED_SECRET_KEY", "super-secret")
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pw@host/db")
    env = sandbox.build_child_env("/tmp/in", "/tmp/out", "/tmp/home")
    assert "SHARED_SECRET_KEY" not in env
    assert "DATABASE_URL" not in env
    assert env["INPUT_DIR"] == "/tmp/in"
    assert env["OUTPUT_DIR"] == "/tmp/out"
    assert env["HOME"] == "/tmp/home"
    assert env["PATH"] == sandbox.SAFE_PATH


def test_rlimit_constants_cover_expected_workload():
    """Guardrail against accidental regressions below the documented workload."""
    assert sandbox.CPU_SECONDS >= 300
    assert sandbox.ADDRESS_SPACE_BYTES >= 2 * 1024 ** 3
    assert sandbox.FILE_SIZE_BYTES >= 500 * 1024 ** 2
    assert sandbox.OPEN_FILES >= 512
    assert sandbox.WALL_CLOCK_TIMEOUT_SECONDS >= 300


@pytest.mark.skipif(sys.platform == "win32", reason="preexec_fn/killpg are POSIX-only")
def test_script_runs_and_returns_output(tmp_path):
    script = tmp_path / "s.py"
    script.write_text("import os; print(os.environ['INPUT_DIR'])")
    input_dir = tmp_path / "in"
    output_dir = tmp_path / "out"
    input_dir.mkdir()
    output_dir.mkdir()

    rc, out, err = asyncio.run(sandbox.run_user_script(
        script_path=str(script),
        cwd=str(tmp_path),
        input_dir=str(input_dir),
        output_dir=str(output_dir),
        timeout_seconds=30,
    ))
    assert rc == 0, err.decode()
    assert str(input_dir) in out.decode()


@pytest.mark.skipif(sys.platform == "win32", reason="preexec_fn/killpg are POSIX-only")
def test_secrets_from_parent_not_leaked_to_child(tmp_path, monkeypatch):
    monkeypatch.setenv("SHARED_SECRET_KEY", "leaked-if-this-shows-up")
    script = tmp_path / "s.py"
    script.write_text("import os; print(os.environ.get('SHARED_SECRET_KEY', '__absent__'))")
    input_dir = tmp_path / "in"
    output_dir = tmp_path / "out"
    input_dir.mkdir()
    output_dir.mkdir()

    rc, out, _ = asyncio.run(sandbox.run_user_script(
        script_path=str(script),
        cwd=str(tmp_path),
        input_dir=str(input_dir),
        output_dir=str(output_dir),
        timeout_seconds=30,
    ))
    assert rc == 0
    assert out.decode().strip() == "__absent__"


@pytest.mark.skipif(sys.platform == "win32", reason="preexec_fn/killpg are POSIX-only")
def test_timeout_kills_process_group(tmp_path):
    """A grandchild spawned by the script must die when the parent times out."""
    script = tmp_path / "s.py"
    script.write_text(textwrap.dedent("""
        import os, subprocess, sys, time
        marker = os.path.join(os.environ['OUTPUT_DIR'], 'grandchild_pid')
        child = subprocess.Popen([sys.executable, '-c',
            "import time,os; open(os.environ['OUTPUT_DIR']+'/grandchild_pid','w').write(str(os.getpid())); time.sleep(60)"],
            env=os.environ)
        time.sleep(30)
    """))
    input_dir = tmp_path / "in"
    output_dir = tmp_path / "out"
    input_dir.mkdir()
    output_dir.mkdir()

    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(sandbox.run_user_script(
            script_path=str(script),
            cwd=str(tmp_path),
            input_dir=str(input_dir),
            output_dir=str(output_dir),
            timeout_seconds=2,
        ))

    # Give the SIGKILL a moment to propagate through the group.
    import time
    time.sleep(1)
    marker = output_dir / "grandchild_pid"
    if not marker.exists():
        pytest.skip("grandchild did not start in time to record its pid")
    pid = int(marker.read_text().strip())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)

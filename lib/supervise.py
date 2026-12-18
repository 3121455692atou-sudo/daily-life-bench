"""Run one native client in a fresh process group. Never persist its raw stream."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

LIMIT_SECONDS = 30 * 60


@dataclass(frozen=True)
class Execution:
    returncode: int
    elapsed_s: float
    timed_out: bool
    stream_error: bool


def supervise(
    argv: list[str],
    cwd: Path,
    env: dict,
    prompt: bytes,
    receive: Callable[[bytes], None],
    *,
    timeout: float = LIMIT_SECONDS,
) -> Execution:
    """Slot starts immediately before launch. Only internal tests use a shorter deadline."""
    import psutil

    if os.name != "posix" or not 0 < timeout <= LIMIT_SECONDS:
        raise ValueError("需要 POSIX 进程组和有效时限")
    start = time.monotonic_ns()
    deadline = start + int(timeout * 1_000_000_000)
    proc = subprocess.Popen(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    failed = threading.Event()
    watched = set()

    def write_input():
        try:
            with proc.stdin:
                proc.stdin.write(prompt)
        except (BrokenPipeError, OSError):
            failed.set()

    def read_events():
        try:
            with proc.stdout:
                for raw in proc.stdout:
                    try:
                        receive(raw)
                    except Exception:
                        failed.set()
        except (ValueError, OSError):
            failed.set()

    def descendants():
        # Some tools start new process groups. Also track them by pid + creation time.
        try:
            watched.update(psutil.Process(proc.pid).children(recursive=True))
        except psutil.NoSuchProcess:
            pass

    def terminate_group():
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        for child in watched:
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass

    writer = threading.Thread(target=write_input, daemon=True)
    reader = threading.Thread(target=read_events, daemon=True)
    try:
        writer.start()
        reader.start()
        while True:
            descendants()
            remaining = (deadline - time.monotonic_ns()) / 1e9
            if remaining <= 0:
                break
            try:
                proc.wait(timeout=min(0.20, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        end = time.monotonic_ns()
    finally:
        terminate_group()
        proc.wait()
    # Tool children must not continue editing after the client reports completion.
    writer.join(timeout=2)
    reader.join(timeout=5)
    if reader.is_alive() or writer.is_alive():
        raise RuntimeError("客户端退出后仍有进程占用数据管道")
    return Execution(proc.returncode, (end - start) / 1e9, end >= deadline, failed.is_set())

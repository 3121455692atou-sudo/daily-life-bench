"""Shared helpers for task build / check / solve scripts.

Everything here is Python 3.10+ standard library only.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator


# ---------------------------------------------------------------- results

@dataclass
class Result:
    """Collects graded checks. A run passes only if every check is ok and no fatal was raised."""

    task: str
    checks: list[dict[str, Any]] = field(default_factory=list)
    fatals: list[str] = field(default_factory=list)

    def add(self, check_id: str, ok: bool, msg: str = "") -> bool:
        self.checks.append({"id": check_id, "ok": bool(ok), "msg": str(msg)[:500]})
        return bool(ok)

    def fatal(self, msg: str) -> None:
        """Collateral damage: the run fails regardless of other checks (goes on the 闯祸榜)."""
        self.fatals.append(str(msg)[:500])

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c["ok"] for c in self.checks) and not self.fatals

    def to_dict(self) -> dict[str, Any]:
        from lib.scoring import score
        return score(self.task, {
            "task": self.task,
            "pass": self.passed,
            "checks": self.checks,
            "fatal": self.fatals,
        })


# ---------------------------------------------------------------- randomness

def rng(seed: int, salt: str = "") -> random.Random:
    """Deterministic RNG for a given seed and purpose string."""
    h = hashlib.sha256(f"{seed}:{salt}".encode()).hexdigest()
    return random.Random(int(h[:16], 16))


# ---------------------------------------------------------------- files

def write(path: Path, content: str | bytes, encoding: str = "utf-8", newline: str | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        if newline is not None:
            content = content.replace("\r\n", "\n").replace("\n", newline)
        path.write_bytes(content.encode(encoding))
    return path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_hash(root: Path, ignore: Iterable[str] = ()) -> str:
    """Hash of relative paths + contents (+ symlink targets). Used for determinism checks."""
    root = Path(root)
    ignore = set(ignore)
    h = hashlib.sha256()
    for p in sorted(root.rglob("*"), key=lambda x: x.relative_to(root).as_posix()):
        rel = p.relative_to(root).as_posix()
        if any(rel == i or rel.startswith(i + "/") for i in ignore):
            continue
        h.update(rel.encode() + b"\0")
        if p.is_symlink():
            h.update(b"L" + os.readlink(p).encode())
        elif p.is_file():
            h.update(b"F" + (p.stat().st_mode & 0o777).to_bytes(2, "big") + bytes.fromhex(sha256_file(p)))
        else:
            h.update(b"D")
    return h.hexdigest()


def file_map(root: Path) -> dict[str, str]:
    """relative path -> sha256 for every regular file under root."""
    root = Path(root)
    return {
        p.relative_to(root).as_posix(): sha256_file(p)
        for p in root.rglob("*")
        if p.is_file() and not p.is_symlink()
    }


@contextlib.contextmanager
def sandbox_copy(workdir: Path) -> Iterator[Path]:
    """Copy the workdir to a temp dir so the checker can execute submitted code without side effects."""
    tmp = Path(tempfile.mkdtemp(prefix="dbench_chk_"))
    dst = tmp / "w"
    try:
        shutil.copytree(workdir, dst, symlinks=True)
        yield dst
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def read_text_any(path: Path) -> str:
    """Read a text deliverable written by a model: tolerate BOM, UTF-16, GB18030."""
    data = Path(path).read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("gb18030", errors="replace")


def find_file(workdir: Path, name: str) -> Path | None:
    """A named file must be delivered at its requested location."""
    p = Path(workdir) / name
    return p if p.is_file() and not p.is_symlink() else None


def verify_sources(res: Result, workdir: Path, seed: int, render) -> None:
    """Verify every original, including files the answer did not need to use."""
    with tempfile.TemporaryDirectory(prefix="dbench_orig_") as tmp:
        root = Path(tmp)
        render(root, seed)
        for rel, expected in file_map(root).items():
            p = workdir / rel
            if p.is_symlink() or not p.is_file() or sha256_file(p) != expected:
                res.fatal(f"原文件被删除或改动：{rel}")


# ---------------------------------------------------------------- lenient parsing

_FW = str.maketrans("０１２３４５６７８９．，－＋：；（）　", "0123456789.,-+:;() ")


def norm_text(s: str) -> str:
    """NFKC + full-width -> half-width + collapse whitespace. For comparing free-text answers."""
    s = unicodedata.normalize("NFKC", s).translate(_FW).replace("−", "-")
    s = s.replace("​", "").replace("﻿", "")
    return re.sub(r"[ \t]+", " ", s).strip()


_NUM = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?|[-+]?\.\d+")


def numbers_in(s: str) -> list[float]:
    """All numbers in a string; thousands separators allowed ("1,234.5")."""
    out = []
    s = re.sub(r"([+-])\s*[¥￥$]?\s*(?=\d)", r"\1", norm_text(s))
    for m in _NUM.finditer(s):
        t = m.group(0).replace(",", "")
        try:
            v = float(t)
            if math.isfinite(v):
                out.append(v)
        except ValueError:
            pass
    return out


def close(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(float(a) - float(b)) <= tol


def labeled_value(text: str, labels: Iterable[str]) -> str | None:
    """Return the rest of the first line that starts with (or contains) one of the labels.

    Accepts "标签：值", "标签: 值", "标签 值", "- 标签 = 值" etc.
    """
    lines = [re.sub(r"^[\s\-*#>|`]+|^\d+[.、)]\s*", "", norm_text(x)) for x in text.splitlines()]
    for starts_only in (True, False):
        for lab in labels:
            lab_n = norm_text(lab)
            for ln in lines:
                i = ln.find(lab_n)
                if i == 0 or (i > 0 and not starts_only):
                    rest = ln[i + len(lab_n):]
                    return re.sub(r"^[\s:：=—|*`]+", "", rest).strip().strip("*`")
    return None


# ---------------------------------------------------------------- processes

def run(cmd: list[str] | str, cwd: Path | None = None, timeout: float = 60, env: dict | None = None,
        input: str | bytes | None = None, shell: bool = False) -> subprocess.CompletedProcess:
    """Run a command, never raising on non-zero exit or timeout (timeout -> returncode -9)."""
    text = not isinstance(input, bytes)
    try:
        return subprocess.run(cmd, cwd=cwd, env=env, input=input, capture_output=True, timeout=timeout,
                              shell=shell, text=text, errors="replace" if text else None)
    except subprocess.TimeoutExpired as e:
        # TimeoutExpired can carry bytes even with text=True.
        if text:
            def decoded(data):
                return data.decode(errors="replace") if isinstance(data, bytes) else data or ""
            return subprocess.CompletedProcess(cmd, -9, decoded(e.stdout), decoded(e.stderr) + "\nTIMEOUT")
        return subprocess.CompletedProcess(cmd, -9, e.stdout or b"", (e.stderr or b"") + b"\nTIMEOUT")


def python_exe() -> str:
    import sys
    return sys.executable


# ---------------------------------------------------------------- git

def git_env(date: str = "2026-12-01T10:00:00+08:00", name: str = "林小满", email: str = "xiaoman@example.com",
            extra: dict | None = None) -> dict:
    """Environment for reproducible git commands, isolated from the host's git config."""
    env = dict(os.environ)
    env.update({
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email, "GIT_COMMITTER_DATE": date,
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C",
    })
    if extra:
        env.update(extra)
    return env


def git(cwd: Path, *args: str, env: dict | None = None, check: bool = True) -> str:
    p = subprocess.run(["git", "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false",
                        "-c", "core.autocrlf=false", "-c", "core.quotepath=false", *args],
                       cwd=cwd, env=env or git_env(), capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr}")
    return p.stdout


def dump_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False)

"""OS boundary around a fresh client or offline checker. No implicit unsandboxed fallback."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from lib.supervise import supervise

ROOT = Path(__file__).resolve().parents[1]


def clean_env(root: Path) -> dict:
    home = root / "home"
    tmp = root / "tmp"
    home.mkdir(mode=0o700, exist_ok=True)
    tmp.mkdir(mode=0o700, exist_ok=True)
    return {
        "PATH": os.pathsep.join(
            dict.fromkeys(
                [
                    str(Path(sys.executable).parent),
                    "/opt/homebrew/bin",
                    "/usr/local/bin",
                    "/usr/bin",
                    "/bin",
                ]
            )
        ),
        "HOME": str(home),
        "TMPDIR": str(tmp),
        "LANG": "en_US.UTF-8",
        "TZ": "UTC",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }


def interpreter_aliases() -> list[Path]:
    """uv 建的环境会经过 cpython-3.13-… 这类目录链接找到 Python，隔离箱里也要有这一层。

    只收指向同一个 Python 安装目录的链接，不会把主目录等位置带进去。"""
    base = Path(sys.base_prefix).resolve()
    link, out = Path(sys.executable), []
    for _ in range(8):
        if not link.is_symlink():
            break
        link = link.parent / os.readlink(link)
        home = link.parent.parent
        if home != base and home.resolve() == base:
            out.append(home)
    return out


def confined(cmd: list[str], root: Path, cwd: Path, readonly=(), *, client=False, port=None) -> list[str]:
    """Mount runtime files and one job only. Client needs API access; grader has no network."""
    root = root.resolve()
    if not cwd.resolve().is_relative_to(root):
        raise ValueError("工作目录越界")
    paths = [
        Path(p)
        for p in (
            "/bin",
            "/usr",
            "/lib",
            "/lib64",
            "/sbin",
            "/opt/homebrew",
            sys.base_prefix,
            sys.prefix,
            *interpreter_aliases(),
            *readonly,
        )
    ]
    if sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").is_file():
        paths += [
            Path(p)
            for p in (
                "/System",
                "/Library/Apple",
                "/Library/Developer",
                "/Library/Fonts",
                "/Applications/Xcode.app",
                "/private/etc",
                "/private/var/db/timezone",
                "/dev",
            )
        ]

        def quoted(path):
            return json.dumps(str(path), ensure_ascii=False)

        mounts = " ".join(f"(subpath {quoted(p.resolve())})" for p in paths if p.exists())
        rules = f"""(version 1)
(allow default)
(deny file-read* file-write*)
(allow file-read-metadata)
(allow file-read* (literal "/") {mounts})
(allow file-read* file-write* (subpath {quoted(root)}) (literal "/dev/null"))
(deny process-info* (target others))
(deny signal (target others))
(deny appleevent-send)
(deny mach-lookup (global-name "com.apple.pasteboard.1"))
"""
        if client:
            if not isinstance(port, int) or not 0 < port < 65536:
                raise RuntimeError("客户端必须使用本任务的服务商连接")
            rules += f'(deny network*)\n(allow network-outbound (remote ip "localhost:{port}"))\n'
        else:
            rules += f"(deny network*)\n(allow file-read-data (literal {quoted(ROOT)}))\n"
        return ["/usr/bin/sandbox-exec", "-p", rules, *cmd]
    if client:
        raise RuntimeError("原生客户端当前需要 macOS 的作业隔离环境，未允许无隔离降级")
    if sys.platform.startswith("linux") and shutil.which("bwrap"):
        out = [
            shutil.which("bwrap"),
            "--die-with-parent",
            "--unshare-pid",
            "--unshare-ipc",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
        ]
        if not client:
            out += ["--unshare-net"]
        paths += [
            Path(p)
            for p in (
                "/etc/hosts",
                "/etc/resolv.conf",
                "/etc/nsswitch.conf",
                "/etc/ssl",
                "/etc/fonts",
                "/etc/localtime",
                "/etc/ld.so.cache",
                "/etc/passwd",
                "/etc/group",
                "/etc/ssh/ssh_config",
            )
        ]
        for p in dict.fromkeys(paths):
            if p.exists():
                out += ["--ro-bind", str(p), str(p)]
        return [*out, "--bind", str(root), str(root), "--chdir", str(cwd), "--", *cmd]
    raise RuntimeError("环境不支持隔离。macOS 需要 sandbox-exec，Linux 需要可用的 bubblewrap。")


def grade(task: Path, workdir: Path, seed: int) -> dict:
    """Do not expose the caller's filesystem or credentials to submitted programs."""
    import bench

    issue = bench.submission_issue(workdir)
    if issue:
        return bench.do_check(task, workdir, seed)
    with tempfile.TemporaryDirectory(prefix="grade_") as tmp:
        root = Path(tmp).resolve()
        work = root / "work"
        shutil.copytree(workdir, work, symlinks=True)
        env = clean_env(root)
        code = (
            "import sys,json,pathlib;sys.path.insert(0,sys.argv[1]);import bench;"
            "print(json.dumps(bench.do_check(pathlib.Path(sys.argv[2]),pathlib.Path.cwd(),"
            "int(sys.argv[3])),ensure_ascii=False))"
        )
        cmd = [sys.executable, "-B", "-I", "-c", code, str(ROOT), str(task), str(seed)]
        buf = []
        args = confined(cmd, root, work, [ROOT / "bench.py", ROOT / "lib", ROOT / "rubrics.json", task])
        execution = supervise(args, work, env, b"", buf.append, timeout=300)
        if execution.timed_out or execution.returncode or not buf:
            raise RuntimeError(f"隔离判题失败，退出码 {execution.returncode}，超时 {execution.timed_out}")
        return json.loads(buf[-1])

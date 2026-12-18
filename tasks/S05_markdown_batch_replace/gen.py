"""Generator for S05: Markdown product rename (preserving code) + TOC generation.

Truth is constructed directly from structured document blocks so code blocks, inline code,
TOC entries, and expected transformed text are all known constructively.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from lib.common import rng, write

_NAME_PAIRS = [
    ("星尘助手", "青岚助手", "stardust", "stardust-cli"),
    ("晨曦笔记", "流光笔记", "dawnnote", "dawnnote-cli"),
    ("云雀看板", "青鸟看板", "larkboard", "lark-cli"),
    ("微光表单", "星河表单", "glimmerform", "glimmer-cli"),
]

_INLINE_RE = re.compile(r"`[^`\n]+`")


def _replace_outside_inline(line: str, old: str, new: str) -> str:
    parts: list[str] = []
    pos = 0
    for m in _INLINE_RE.finditer(line):
        parts.append(line[pos:m.start()].replace(old, new))
        parts.append(m.group(0))
        pos = m.end()
    parts.append(line[pos:].replace(old, new))
    return "".join(parts)


def _build_doc(seed: int) -> dict:
    r = rng(seed, "s05_doc")
    old_name, new_name, pkg, cli = _NAME_PAIRS[seed % len(_NAME_PAIRS)]
    ver = f"v2.{r.randint(1, 8)}"
    port = r.choice([8080, 8443, 9000, 9090])
    timeout_s = r.choice([15, 20, 30, 45])
    workers = r.choice([2, 4, 8])
    region = r.choice(["华东一区", "华北二区", "西南一区"])

    # Structured sections so we can vary ordering/selection deterministically by seed
    sec_overview = [
        ("h2", f"一、{old_name} 概述"),
        ("p", f"{old_name} 是一套面向中小团队的轻量级协作工具，当前稳定版本为 {ver}。本手册介绍 {old_name} 的部署流程、配置方式及日常排障步骤。"),
        ("p", f"为保障老版本平滑迁移，系统仍会读取旧环境变量 `APP_NAME=\"{old_name}\"`，但在管理后台和对外文档中统一使用 {old_name} 的最新称呼。"),
        ("h3", f"1.1 {old_name} 核心能力"),
        ("ul", [
            f"统一工作台：在 {old_name} 控制台里集中管理任务、提醒与审批记录。",
            f"灵活集成：支持通过 Webhook 与 `{old_name}_hook` 适配器对接内部系统。",
            f"低资源占用：单节点默认仅需 {workers} 个工作进程即可支撑日常团队访问。",
        ]),
        ("h3", "1.2 运行环境要求"),
        ("p", f"部署 {old_name} 服务端前，请确认服务器已安装 Python 3.10 及以上版本，并在防火墙中放行 `{port}` 端口。"),
        ("p", f"如果此前机器上运行过旧版 {old_name}，请先检查旧配置文件 `{old_name}_v1.yaml` 是否仍在 `/etc/{pkg}/` 下，暂时不要删除以便回滚。"),
    ]

    sec_install = [
        ("h2", f"二、安装与启动 {old_name}"),
        ("p", f"推荐使用独立虚拟环境安装 {old_name}，避免和宿主机其他依赖发生版本冲突。"),
        ("h3", "2.1 安装依赖包"),
        ("p", f"执行以下命令安装 {old_name} 服务端组件，注意启动参数里的 `--service={old_name}` 属于历史兼容标识，请保持原样不要改动："),
        ("code", "bash", [
            f"# 安装 {old_name} 运行依赖",
            f"python3 -m venv /opt/{pkg}/venv",
            f"/opt/{pkg}/venv/bin/pip install {pkg}=={ver.lstrip('v')}",
            f"{cli} init --service=\"{old_name}\" --port={port}",
        ]),
        ("h3", f"2.2 验证 {old_name} 启动状态"),
        ("p", f"服务拉起后，可通过健康检查接口确认 {old_name} 是否正常工作。正常情况下接口会返回包含 `{old_name}` 标识的 JSON 响应："),
        ("code", "json", [
            "{",
            f'  "service": "{old_name}",',
            f'  "version": "{ver}",',
            '  "status": "ok",',
            f'  "region": "{region}"',
            "}",
        ]),
        ("p", f"若端口无响应，请先查看 {old_name} 的标准错误日志，确认 `{port}` 未被其他进程占用。"),
    ]

    sec_config = [
        ("h2", f"三、配置 {old_name} 参数"),
        ("p", f"{old_name} 启动时会依次读取默认配置与本地覆盖文件。以下说明日常最常调整的参数项。"),
        ("h3", "3.1 核心配置文件说明"),
        ("p", f"主配置文件位于 `config/{pkg}.yaml`。其中 `legacy_title: \"{old_name}\"` 字段供旧客户端握手校验，修改后会导致老客户端断连，切勿替换："),
        ("code", "yaml", [
            f"# {old_name} 服务端基础配置",
            "server:",
            f"  legacy_title: \"{old_name}\"",
            f"  listen_port: {port}",
            f"  workers: {workers}",
            f"  timeout_sec: {timeout_s}",
            "logging:",
            f"  tag: \"{old_name}_prod\"",
            "  level: INFO",
        ]),
        ("h3", "3.2 常用环境变量"),
        ("ul", [
            f"`APP_NAME=\"{old_name}\"`：历史日志采集脚本依赖该字符串，升级 {old_name} 时保持不变。",
            f"`APP_PORT={port}`：指定 {old_name} 监听端口，优先级高于配置文件。",
            f"`APP_TIMEOUT={timeout_s}`：控制 {old_name} 上游接口超时时间（秒）。",
        ]),
    ]

    sec_sdk = [
        ("h2", "四、Python SDK 调用示例"),
        ("p", f"业务系统可以通过官方 SDK 连接 {old_name} 接口，实现定时同步与消息推送。"),
        ("h3", f"4.1 初始化 {old_name} 客户端"),
        ("p", f"下面示例演示如何调用 `{pkg}.Client(app=\"{old_name}\")` 建立连接并发送一条测试通知，代码中传给 `app` 参数的旧名称仅用于签名校验："),
        ("code", "python", [
            f"# 连接 {old_name} 服务端并发送测试消息",
            f"from {pkg} import Client",
            "",
            f'client = Client(endpoint="http://127.0.0.1:{port}", app="{old_name}")',
            "resp = client.send_notice(",
            '    channel="ops",',
            f'    title="{old_name} 心跳检查",',
            f"    timeout={timeout_s},",
            ")",
            'print("返回结果:", resp["status"])',
        ]),
        ("h3", "4.2 批量同步注意事项"),
        ("p", f"批量写入数据时，建议每次提交不超过 100 条记录，并在失败后按指数退避重试。调用 {old_name} 批量接口时如遇到 `429` 限流状态码，请适当降低并发。"),
        ("p", f"如果在测试脚本里引用了 `{old_name}_mock.json` 夹具文件，也请保持该文件名不变，方便自动化回归测试继续跑通。"),
    ]

    sec_ops = [
        ("h2", f"五、{old_name} 运维与常见问题"),
        ("p", f"日常维护 {old_name} 时，建议每周备份一次 SQLite/PostgreSQL 数据目录，并在变更前保留配置快照。"),
        ("h3", "5.1 日志查看与轮转"),
        ("p", f"{old_name} 默认将日志输出到 `/var/log/{pkg}/app.log`，可以使用下面的命令快速排查报错："),
        ("code", "bash", [
            f"# 过滤 {old_name} 最近 100 行错误日志",
            f'grep "{old_name}" /var/log/{pkg}/app.log | tail -n 100',
        ]),
        ("h3", "5.2 常见故障排查"),
        ("ul", [
            f"启动报权限不足：检查 `/var/log/{pkg}` 目录属主是否与运行 {old_name} 的系统用户一致。",
            f"客户端提示签名错误：核对代码中的 `app=\"{old_name}\"` 与配置文件 `legacy_title` 是否保持了原始兼容值。",
            f"界面响应偏慢：适当调大 {old_name} 配置里的 `workers` 数量（当前推荐 {workers}），并排查磁盘 IO。",
        ]),
        ("h3", f"5.3 联系 {old_name} 支持团队"),
        ("p", f"如遇本手册未覆盖的问题，请整理 {old_name} 版本号（{ver}）、复现步骤以及脱敏日志，在内部工单系统提交给平台运维组。"),
    ]

    # Seed-parametrized optional 6th section to vary length and TOC entries across seeds
    sec_backup = [
        ("h2", f"六、{old_name} 数据备份与恢复"),
        ("p", f"为防止误操作导致数据丢失，{old_name} 提供了命令行快照工具，可配合定时任务每日自动归档。"),
        ("h3", "6.1 执行定期备份"),
        ("p", f"运行 `{cli} backup --tag={old_name}_daily` 即可生成压缩快照，建议将备份文件同步到异地对象存储。"),
        ("h3", f"6.2 从快照恢复 {old_name}"),
        ("p", f"恢复前请先停止 {old_name} 主进程，确认目标目录为空后再执行导入命令，并在重启后抽检核心业务数据。"),
    ]

    sections = [sec_overview, sec_install, sec_config, sec_sdk, sec_ops]
    if seed % 2 == 1:
        sections.append(sec_backup)

    # Render original markdown AND constructively compute expected artifacts
    header_orig = [
        f"# {old_name} 使用与部署手册",
        "",
        f"本文档为 {old_name}（{ver}）的日常使用、配置及运维参考手册，适用于部署在 {region} 的内部环境。",
        "",
    ]
    header_new = [_replace_outside_inline(ln, old_name, new_name) for ln in header_orig]

    orig_body_lines: list[str] = []
    new_body_lines: list[str] = []
    fenced_blocks: list[str] = []
    inline_codes: list[str] = []
    toc_entries: list[tuple[int, str]] = []

    # Collect inline codes in header (if any)
    for ln in header_orig:
        inline_codes.extend(_INLINE_RE.findall(ln))

    for sec in sections:
        for block in sec:
            kind = block[0]
            if kind == "h2":
                txt = block[1]
                orig_line = f"## {txt}"
                new_txt = _replace_outside_inline(txt, old_name, new_name)
                new_line = f"## {new_txt}"
                orig_body_lines.extend([orig_line, ""])
                new_body_lines.extend([new_line, ""])
                toc_entries.append((2, new_txt))
                inline_codes.extend(_INLINE_RE.findall(orig_line))
            elif kind == "h3":
                txt = block[1]
                orig_line = f"### {txt}"
                new_txt = _replace_outside_inline(txt, old_name, new_name)
                new_line = f"### {new_txt}"
                orig_body_lines.extend([orig_line, ""])
                new_body_lines.extend([new_line, ""])
                toc_entries.append((3, new_txt))
                inline_codes.extend(_INLINE_RE.findall(orig_line))
            elif kind == "p":
                txt = block[1]
                orig_body_lines.extend([txt, ""])
                new_body_lines.extend([_replace_outside_inline(txt, old_name, new_name), ""])
                inline_codes.extend(_INLINE_RE.findall(txt))
            elif kind == "ul":
                for item in block[1]:
                    orig_line = f"- {item}"
                    orig_body_lines.append(orig_line)
                    new_body_lines.append(_replace_outside_inline(orig_line, old_name, new_name))
                    inline_codes.extend(_INLINE_RE.findall(orig_line))
                orig_body_lines.append("")
                new_body_lines.append("")
            elif kind == "code":
                lang, code_lines = block[1], block[2]
                fence_block = [f"```{lang}", *code_lines, "```"]
                fenced_blocks.append("\n".join(fence_block))
                orig_body_lines.extend(fence_block)
                orig_body_lines.append("")
                new_body_lines.extend(fence_block)
                new_body_lines.append("")

    # Strip trailing blank line, end with single \n
    while orig_body_lines and orig_body_lines[-1] == "":
        orig_body_lines.pop()
    while new_body_lines and new_body_lines[-1] == "":
        new_body_lines.pop()

    orig_full = "\n".join(header_orig + ["<!-- TOC -->", ""] + orig_body_lines) + "\n"
    toc_lines = [
        (f"- {title}" if lvl == 2 else f"  - {title}")
        for lvl, title in toc_entries
    ]
    new_full = "\n".join(header_new + toc_lines + [""] + new_body_lines) + "\n"

    note_text = (
        "产品更名说明\n\n"
        f"旧产品名：{old_name}\n"
        f"新产品名：{new_name}\n"
    )

    orig_md_bytes = orig_full.encode("utf-8")
    note_bytes = note_text.encode("utf-8")

    return {
        "old_name": old_name,
        "new_name": new_name,
        "orig_md_bytes": orig_md_bytes,
        "note_bytes": note_bytes,
        "orig_hashes": {
            "项目手册.md": hashlib.sha256(orig_md_bytes).hexdigest(),
            "更名说明.txt": hashlib.sha256(note_bytes).hexdigest(),
        },
        "header_new_nonempty": [ln for ln in header_new if ln.strip()],
        "fenced_blocks": fenced_blocks,
        "inline_codes": inline_codes,
        "toc": toc_entries,
        "expected_body_lines": new_body_lines,
        "expected_full": new_full,
    }


def render(workdir: Path, seed: int) -> None:
    d = _build_doc(seed)
    write(workdir / "项目手册.md", d["orig_md_bytes"])
    write(workdir / "更名说明.txt", d["note_bytes"])


def truth(seed: int) -> dict:
    d = _build_doc(seed)
    return {
        "old_name": d["old_name"],
        "new_name": d["new_name"],
        "orig_hashes": d["orig_hashes"],
        "header_new_nonempty": d["header_new_nonempty"],
        "fenced_blocks": d["fenced_blocks"],
        "inline_codes": d["inline_codes"],
        "toc": d["toc"],
        "expected_body_lines": d["expected_body_lines"],
    }

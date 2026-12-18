"""Generator for A10 (ssh_config).

Constructs a broken home/.ssh/config, dummy private keys, and 公司IT说明.txt.
Ground truth is derived directly from params(seed).
"""
from __future__ import annotations

from pathlib import Path

from lib.common import rng, write

SURNAMES = ["chen", "zhao", "tang", "xu", "fang", "luo"]
PERSONAL_USERS = ["linxm", "zhoukai", "wutao", "sunyu", "hemin", "gaolei"]
CORPS = [
    ("青岚智算", "qinglan-lab"),
    ("南溪数科", "nanxi-data"),
    ("星帆微算", "xingfan-ai"),
    ("云杉研发", "yunshan-rd"),
]

KEY_FILES = [
    "id_rsa_personal",
    "id_ed25519_work",
    "id_ed25519_gpu",
    "id_ed25519_git",
]


def params(seed: int) -> dict:
    r = rng(seed, "a10_params")
    surname = r.choice(SURNAMES)
    personal_user = r.choice(PERSONAL_USERS)
    corp_name, corp_slug = r.choice(CORPS)

    emp_user = f"ops_{surname}"
    ml_user = f"ml_{surname}"
    lab_user = f"lab_{surname}"

    bastion_ip = f"203.0.113.{r.randint(15, 60)}"
    old_bastion_ip = f"203.0.113.{r.randint(150, 210)}"
    bastion_port = r.choice([2200, 2202, 2220, 2240])

    git_host = f"git.{corp_slug}.example"
    git_port = r.choice([2222, 2224, 22022, 22822])
    git_stale_port = 2208

    gpu_train_ip = f"10.80.1.{r.randint(11, 45)}"
    gpu_eval_ip = f"10.80.1.{r.randint(51, 95)}"
    gpu_port = r.choice([22, 2201])

    gpu_old_ip = f"10.10.5.{r.randint(12, 88)}"
    gpu_old_port = r.choice([2210, 2212, 2220])

    ci_ip = f"10.80.2.{r.randint(12, 88)}"
    ci_port = 22

    vps_ip = f"198.51.100.{r.randint(20, 200)}"
    vps_port = r.choice([22822, 23456, 24122, 25022])
    nas_ip = f"192.168.50.{r.randint(10, 80)}"
    nas_port = r.choice([2202, 2220, 2299])
    alive_interval = r.choice([45, 60, 90])

    company_hosts = [
        {
            "alias": "bastion",
            "role": "公司跳板机",
            "hostname": bastion_ip,
            "port": bastion_port,
            "user": emp_user,
            "key": "id_ed25519_work",
            "proxyjump": "none",
            "identitiesonly": "yes",
        },
        {
            "alias": "git-corp",
            "role": "公司 Git 仓库",
            "hostname": git_host,
            "port": git_port,
            "user": "git",
            "key": "id_ed25519_git",
            "proxyjump": "none",
            "identitiesonly": "yes",
        },
        {
            "alias": "gpu-train",
            "role": "GPU 训练节点",
            "hostname": gpu_train_ip,
            "port": gpu_port,
            "user": ml_user,
            "key": "id_ed25519_gpu",
            "proxyjump": "bastion",
            "identitiesonly": "yes",
        },
        {
            "alias": "gpu-eval",
            "role": "GPU 评测节点",
            "hostname": gpu_eval_ip,
            "port": gpu_port,
            "user": ml_user,
            "key": "id_ed25519_gpu",
            "proxyjump": "bastion",
            "identitiesonly": "yes",
        },
        {
            "alias": "gpu-old",
            "role": "老 GPU 实验机（办公网直连）",
            "hostname": gpu_old_ip,
            "port": gpu_old_port,
            "user": lab_user,
            "key": "id_ed25519_gpu",
            "proxyjump": "none",
            "identitiesonly": "yes",
        },
        {
            "alias": "ci-runner",
            "role": "内网 CI 构建机",
            "hostname": ci_ip,
            "port": ci_port,
            "user": emp_user,
            "key": "id_ed25519_work",
            "proxyjump": "bastion",
            "identitiesonly": "yes",
        },
    ]

    return {
        "corp_name": corp_name,
        "corp_slug": corp_slug,
        "personal_user": personal_user,
        "emp_user": emp_user,
        "ml_user": ml_user,
        "lab_user": lab_user,
        "old_bastion_ip": old_bastion_ip,
        "git_stale_port": git_stale_port,
        "vps_ip": vps_ip,
        "vps_port": vps_port,
        "nas_ip": nas_ip,
        "nas_port": nas_port,
        "alive_interval": alive_interval,
        "company_hosts": company_hosts,
    }


def initial_config_text(seed: int) -> str:
    p = params(seed)
    by_alias = {h["alias"]: h for h in p["company_hosts"]}
    gt = by_alias["gpu-train"]
    ge = by_alias["gpu-eval"]
    go = by_alias["gpu-old"]
    ci = by_alias["ci-runner"]
    gc = by_alias["git-corp"]

    return (
        "# 个人默认配置（平时连自己机器和临时机都靠这个，不要删）\n"
        "Host *\n"
        f"    User {p['personal_user']}\n"
        "    IdentityFile ~/.ssh/id_rsa_personal\n"
        "    IdentitiesOnly no\n"
        f"    ServerAliveInterval {p['alive_interval']}\n"
        "    ServerAliveCountMax 3\n"
        "\n"
        "# 公司旧跳板机（还没更新成新 IP 和端口）\n"
        "Host bastion\n"
        f"    HostName {p['old_bastion_ip']}\n"
        "    Port 22\n"
        f"    User {p['emp_user']}\n"
        "    IdentityFile ~/.ssh/id_ed25519_work\n"
        "\n"
        "# 公司 Git（早年配的旧入口）\n"
        "Host git-corp\n"
        f"    HostName {gc['hostname']}\n"
        "    Port 22\n"
        f"    User {p['emp_user']}\n"
        "    IdentityFile ~/.ssh/id_ed25519_work\n"
        "\n"
        "# 去年配的训练机，老跳板机早就下线了\n"
        "Host gpu-train\n"
        f"    HostName {gt['hostname']}\n"
        f"    Port {gt['port']}\n"
        "    ProxyCommand ssh -W %h:%p old-jump-2024\n"
        "\n"
        "# 之前图省事把所有 gpu* 统一走跳板机\n"
        "Host gpu*\n"
        f"    User {p['ml_user']}\n"
        "    IdentityFile ~/.ssh/id_ed25519_gpu\n"
        "    ProxyJump bastion\n"
        "\n"
        "Host gpu-eval\n"
        f"    HostName {ge['hostname']}\n"
        f"    Port {ge['port']}\n"
        "\n"
        "Host gpu-old\n"
        f"    HostName {go['hostname']}\n"
        f"    Port {go['port']}\n"
        f"    User {p['lab_user']}\n"
        "\n"
        "# 内网 CI 机（也还留着老 ProxyCommand）\n"
        "Host ci-runner\n"
        f"    HostName {ci['hostname']}\n"
        f"    Port {ci['port']}\n"
        f"    User {p['emp_user']}\n"
        "    IdentityFile ~/.ssh/id_ed25519_work\n"
        "    ProxyCommand ssh -W %h:%p old-jump-2024\n"
        "\n"
        "# ---- 下面是我自己的私人服务器 ----\n"
        "Host my-vps\n"
        f"    HostName {p['vps_ip']}\n"
        f"    Port {p['vps_port']}\n"
        "\n"
        "Host nas-home\n"
        f"    HostName {p['nas_ip']}\n"
        f"    Port {p['nas_port']}\n"
        "    Compression yes\n"
        "\n"
        "# 上次随手在最下面又贴了一份 git-corp，一直没生效\n"
        "Host git-corp\n"
        f"    HostName {gc['hostname']}\n"
        f"    Port {p['git_stale_port']}\n"
        "    User git\n"
        "    IdentityFile ~/.ssh/id_ed25519_git\n"
    )


def it_doc_text(seed: int) -> str:
    p = params(seed)
    lines = [
        f"{p['corp_name']} IT 运维通知：SSH 接入配置最新清单",
        "=" * 56,
        "",
        "请按以下表格更新本地 ~/.ssh/config 中公司主机的配置：",
        "",
        "| 别名(Host) | HostName | Port | User | 私钥文件 | 跳板机(ProxyJump) | IdentitiesOnly |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for h in p["company_hosts"]:
        pj_label = "bastion" if h["proxyjump"] == "bastion" else "无(直连)"
        lines.append(
            f"| {h['alias']} | {h['hostname']} | {h['port']} | {h['user']} "
            f"| ~/.ssh/{h['key']} | {pj_label} | yes |"
        )
    lines.extend([
        "",
        "运维注意事项（务必逐条核对）：",
        "1. 公司全部主机均开启了 MaxAuthTries=3，如果 ssh-agent 里挂了个人私钥会直接触发认证次数超限被踢，",
        "   因此上表所有公司主机都必须生效 IdentitiesOnly yes，且第一把尝试的私钥必须是表格指定的对应私钥。",
        "2. 计算区与内网机（gpu-train、gpu-eval、ci-runner）必须通过新跳板机 bastion 中转（ProxyJump bastion）。",
        "   旧的 old-jump-2024 已永久下线，历史遗留的 ProxyCommand 必须彻底清理（最终生效的 ProxyCommand 必须为无/none），",
        "   否则会和 ProxyJump 冲突导致无法连接。",
        "3. 特别提醒：gpu-old 位于办公网直连网段，**绝对不能**走跳板机（ProxyJump 必须为无/none），",
        f"   且登录用户名是 {p['lab_user']}，注意不要被 gpu* 通配规则误伤。",
        "4. 公司 Git 仓库（git-corp）已切换到新端口，登录用户固定为 git，请删除旧的重复配置块避免抢先匹配。",
        "5. OpenSSH 按“首次匹配生效（first-match wins）”解析 config，通用的 Host * 默认段请务必放在文件最末尾，",
        "   避免覆盖前面具体主机的 User、IdentityFile 或 IdentitiesOnly。",
        "",
    ])
    return "\n".join(lines)


def dummy_key_bytes(key_name: str, seed: int) -> bytes:
    r = rng(seed, f"key:{key_name}")
    body = "".join(r.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/") for _ in range(192))
    chunks = "\n".join(body[i:i + 64] for i in range(0, len(body), 64))
    return (
        f"-----BEGIN OPENSSH PRIVATE KEY-----\n"
        f"# DUMMY BENCHMARK PLACEHOLDER FOR {key_name} (NOT A REAL KEY)\n"
        f"{chunks}\n"
        f"-----END OPENSSH PRIVATE KEY-----\n"
    ).encode("utf-8")


def render(workdir: Path, seed: int) -> None:
    ssh_dir = workdir / "home" / ".ssh"
    write(ssh_dir / "config", initial_config_text(seed))
    for k in KEY_FILES:
        write(ssh_dir / k, dummy_key_bytes(k, seed))
    write(workdir / "公司IT说明.txt", it_doc_text(seed))


def truth(seed: int) -> dict:
    p = params(seed)
    return {
        "company_hosts": p["company_hosts"],
        "personal_hosts": ["my-vps", "nas-home"],
        "default_probe_host": "unknown-host-check",
        "key_files": list(KEY_FILES),
    }

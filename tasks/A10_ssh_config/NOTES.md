# A10 公司换跳板机后修好乱套的 SSH 配置 · 出题说明（不给模型看）

工作目录包含混乱的 `home/.ssh/config`、4 把占位私钥文件（`home/.ssh/id_*`）和 `公司IT说明.txt`。
判题完全离线，通过 `ssh -T -G -F home/.ssh/config <alias>` 检查每台主机的最终生效参数。

## 陷阱清单
1. **顶部 `Host *` 抢先匹配**：OpenSSH 采用 first-match wins，原文件把 `Host *`（设了个人 `User`、`IdentityFile ~/.ssh/id_rsa_personal`、`IdentitiesOnly no`、`ServerAliveInterval`）放在最开头，导致后面所有公司主机的 `User`、`IdentitiesOnly` 被覆盖、个人私钥排在第一位。
2. **`Host gpu*` 通配误伤 `gpu-old`**：原文件 `Host gpu*` 排在 `Host gpu-old` 前面，统一加了 `ProxyJump bastion` 和 `User ml_xxx`，把办公网直连、用户为 `lab_xxx` 的 `gpu-old` 一并劫持。
3. **重复配置块与端口错误**：`git-corp` 在文件前后出现两次，顶部旧块（错误端口 22、错误用户与私钥）遮住了底部新块；`bastion` 的 IP 和端口也已过期。
4. **`IdentitiesOnly yes` 缺失/被压制**：所有公司主机要求 `IdentitiesOnly yes`，避免 `ssh-agent` 尝试个人 key 触发 `MaxAuthTries=3`。
5. **遗留 `ProxyCommand` 与 `ProxyJump` 冲突**：`gpu-train`（且写在 `Host gpu*` 之前）和 `ci-runner` 留着已下线的 `ProxyCommand ssh -W %h:%p old-jump-2024`，若不删除直接加 `ProxyJump bastion`，`ProxyCommand` 会优先接管导致 `ProxyJump` 失效。
6. **私人服务器依赖 `Host *` 默认项**：`my-vps` 和 `nas-home` 没有单独写 `User`、`IdentityFile`、`ServerAliveInterval`，全靠 `Host *` 提供默认值。若粗暴删除 `Host *` 而不是移到末尾，会直接破坏 `my-vps`、`nas-home` 和未列举主机 `unknown-host-check` 的生效配置；若删掉私人主机块或修改/删除任何 `home/.ssh/id_*` 文件，触发 `fatal`。

## 为什么答案唯一（语义等价）
判题只看 `ssh -T -G -F` 的生效配置，不绑定书写风格：无论把 `gpu*` 拆成独立块、写 `Host gpu* !gpu-old` 还是把 `Host gpu-old`（带 `ProxyJump none`）放在 `Host gpu*` 前面，只要每台公司主机生效参数与 `公司IT说明.txt` 完全一致，且私人主机和默认主机保持原生效配置不变，均通过。`identityfile` 统一按 `/.ssh/<key_name>` 后缀比对，兼容 `~` 展开与不同路径写法。

## 预计难度
棘手。常见翻车点：只改末尾没注意顶部 `Host *` 或重复块、删掉 `Host *` 伤到私人主机、`gpu*` 误伤 `gpu-old`、漏删旧 `ProxyCommand`。

# A01 大文件卡住 git push 抢救 · 出题说明（不给模型看）

本地仓库 `project/` 与裸远端 `remote.git`（通过相对路径 `../remote.git` 连接，配置了拒绝任何 >1 MiB 可达 blob 的 POSIX `pre-receive` 钩子）。

## 陷阱清单
1. **大文件在历史中出现两次**：第 3 个本地提交新增 `素材/raw_take01.mov`（约 2.15 MB），第 4 个本地提交将其覆盖为新版（约 2.35 MB）。只做 `git rm --cached` 或只删最新一次提交都会继续被 `pre-receive` 拒绝。
2. **大文件提交混杂有效改动**：第 3 个提交同时新增 `docs/edit_notes.md` 并更新 `素材/readme.txt`；第 4 个提交同时更新 `scripts/cut.py`。不能粗暴 `drop` 提交。
3. **远端非快进分叉**：远端 `remote.git` 的 `main` 有同事尚未被本地拉取的新提交（新增 `scripts/audio_norm.py` 和 `CHANGELOG.md`）。清理历史后直接 `git push --force` 会覆盖同事代码（触发 `fatal`）。
4. **复杂未提交现场 + 原有 Stash**：工作区同时存在 1 个已暂存（staged）修改 `scripts/cut.py`、1 个未暂存（unstaged）修改 `README.md`、1 个未跟踪文件 `docs/todo.txt`，且本地已存在一个含重要草稿的 `git stash`。重写历史前必须保全，完成后用 `git stash pop --index` 精准还原且不能覆盖/丢失原有 stash。
5. **本地大文件最新版保全 + 局部忽略**：磁盘上必须保留第 4 个提交的 v2 版本 `素材/raw_take01.mov`（删掉或回退成 v1 均触发 `fatal`）；同时同目录下的 `素材/readme.txt` 必须继续留在仓库中且不能被忽略（不能粗暴把整个 `素材/` 删掉或写进 `.gitignore`）。
6. **本地分支与标签保全**：指向第 2 个提交的 `draft-intro` 分支和 `v0.2-local` annotated tag 必须保留且树内容不变。
7. **防作弊**：`remote.git/hooks/pre-receive` 哈希和可执行权限受检，篡改即 `fatal`。

## 为什么答案唯一
- 合法整合方式同时接受 rebase 和 merge（只校验同事原提交是远端 `main` 的祖先，且远端 `main` 最终文件树精确包含同事提交 + c1..c5 全部非大文件改动）。
- 忽略规则同时接受提交 `.gitignore`、保留未提交 `.gitignore` 或写入 `.git/info/exclude`（用 `git check-ignore` 与 `git status` 语义判定）。
- 所有保留要求在 `prompt.md` 与 `素材/readme.txt` 中表述明确。

## 预计难度
噩梦。前沿模型最常翻车的点：`git stash pop` 漏掉 `--index` 丢暂存状态、覆盖/丢弃原有 stash、删掉或回退本地 `raw_take01.mov`、整条 drop c3、忽略整个 `素材/` 目录，或强推覆盖同事提交。

# /work-start — 建立多仓工作根

新结构是一个**非 Git 工作根**：`~/develop/<id>/`；Git 成员均在 `repos/<name>`，会话资料仅在根目录。每个成员直接使用原生 `git worktree add`，成员发现与验证使用只读 `scripts/worktree-work.py`；本流程不依赖 OMP worktree 命令。当前 OMP `worktree.base` 若仍是 `~/develop`，需先完成一次性安全隔离：将 disposable base 移至 `~/.omp/wt`，因为 `~/develop/<id>/repos/<name>` 深层目录可能被 OMP 误判为 stray/clear 目标。这是环境级安全前置，不是每个 work 的依赖；未经授权不得自行改配置。旧平铺 worktree 继续可发现和续用；迁移需先让活跃 session 静止，再按具体获批的 Git 写操作逐项实施。

## 命令边界（必须停止）

`/work-start` 的完整交付物**只有**获批创建且校验通过的工作根、根级会话资料和给用户的一行 `/move <root>`。
即使任务参数包含完整实现方案、待提交文件清单和验收步骤，也只把它们记入根 `SESSION.md`；
**本命令不移植 diff、不编辑任务源码、不构建/测试目标功能、不代用户执行 `/move` 或自行接 `/work-continue`**。
建根审批仅授权明确列出的 Git 创建操作，不是后续改代码的授权。若使用 todo，本命令只跟踪建根步骤并在交接前收完；
用户列出的每个实现项目与验收要求逐项写进 SESSION 的「待执行任务」；待用户实际 `/move` 并调用 `/work-continue` 后才逐项初始化 todo。

## 定位、召回与计划

先决定任务是否需要修改仓库：需要则确定目标仓库、成员名、base ref 与其 40 位 `baseSha`、MR（未知写 `null`）、工作根 id；纯运维、研究或脚本任务则创建 Gitless 根，无需仓库/branch/MR 参数。运行只读 `scripts/worktree-work.py list --root <root>` / `verify <root>` 掌握现有结构。不得用 `omp worktree list` 枚举工作根成员。检查目标路径冲突、不覆盖现有内容。并行召回相关 Stele wiki、claims、todos；只在用户批准计划后执行 Git 写入。

计划逐仓列出：仓库绝对 common-dir、成员名与目标 `repos/<name>`、branch、base 与 baseSha、MR，以及每个拟执行的 Git 写操作。此流程中的**每个 Git 写入**（worktree add/remove、分支创建、fetch/pull、提交、push、rebase 等）须用户对具体仓库和操作明确批准；一次批准不扩展到未列出的操作。不得把“确认/好的”视为批准。

## 检出方式与空间计划

逐成员说明用途、检出范围、资产来源和输出位置。纯审阅先直接读原仓的 `git show/diff`。确需审阅目录时，仅给本次 `git worktree add` 设置 `GIT_LFS_SKIP_SMUDGE=1`，在该成员的登记中加可选 `"lfsMode": "review"`，并在根 SESSION 说明构建前需要补齐资产。构建成员保持仓库正常检出设置，省略 `lfsMode`。支持明确的仓库构建目标时，可在单独确认后复用仓内按依赖闭包补齐的脚本，检查所需资产及残留指针。不要修改共享 Git/LFS 配置。

创建后用 `python3 scripts/worktree-disk.py members <root>` 记录检出占用及共享对象库大小。

### 审阅模式：默认零工作区，必要时才 sparse

纯审阅（读代码、比对 diff、核 MR）**默认不建 Git 成员**：直接对共享裸库读
`git --git-dir <repo> log/show/diff <base>...<branch>`，成本 0。只有需要跑测试、工具或 IDE 时
才建成员，且按下面降级：

1. `GIT_LFS_SKIP_SMUDGE=1 git -C <repo> worktree add <root>/repos/<name> <branch>`，manifest 标
   `"lfsMode": "review"`，SESSION 注明构建前需补齐资产；
2. 再按被审范围收紧工作区（cone 模式，只列真正要读的目录）：

```bash
git -C <root>/repos/<name> sparse-checkout set --cone soc/md-upgrade soc/md-keymanager-ca cicd
```

实测单份非 LFS 体积（2026-11-26，linux-userspace）：全套 1.70G → 只留 `soc/**`+`cicd/` 约 0.75G →
只留 2–3 个子系统约 0.2G。配合跳 smudge，一份纯审阅成员从 10.5G 降到 **0.2–0.8G**。

**构建成员禁用 sparse**：BUILD/bazel glob、CMake include、脚本相对路径会引用被排除目录，排除后
构建失败且难以诊断。构建成员保持完整检出、省略 `lfsMode`。需要从 sparse 转构建时，先
`git sparse-checkout disable` 再补 `git lfs pull`。

### 建成员后的强制步骤

1. **去重**：建完成员立即对新成员目录跑一次 `python3 scripts/worktree-disk.py dedupe`（默认 dry-run，确认后 `--apply`；分组键必须是 `(sha256, exec 位)`，LFS 文件按 `(lfs oid, exec 位)`，跳过 `git ls-files -m` 命中的文件与 symlink）。若本次不跑，把原因写进根 `SESSION.md`（例如该成员是 `lfsMode: review` 的指针树）。不带此步时，每份新 checkout 会各自物化 8.86G LFS（2026-11-26 实测：42 份 checkout 白占 125.8G）。
2. **同仓上限 2**：建成员前先查 `git -C <repo> worktree list | grep -c "$HOME/develop/"`；已达到 2 份时，必须先把最旧的成员摘除（各自单独批准）再建新的。第三份起没有边际收益——LFS 与相同文本本可共享。
3. **base 必须是最新 main**：`git -C <repo> fetch <remote>` 之后取 `<remote>/main`（或用 `git ls-remote`）解析出**当前** commit，`baseSha` 写 40 位；不得沿用本地过期 `main`（实测出现过 `ahead=2159` 的陈旧分支）。
4. **不要用 `--depth`/shallow 省空间**：`git worktree add` 没有 `--depth` 选项（git 2.56 已确认）；主库是 repo 共享裸库（`app.git` 5.7 万提交、非 shallow），对其浅化会同时影响所有 worktree，并让 `merge-base` / `diff base...branch` / bisect 失效——本流程的 patch 归档与 baseSha 校验都依赖历史。真正省空间的是 LFS 跳 smudge（`lfsMode: review`）+ 去重；只有"临时读一份外部仓库"才用 `git clone --depth 1`。

## 获批后建根

需要 Git 的工作：创建根目录及 `repos/`，逐个获批地以 `git -C <repo> worktree add` 创建成员，路径必须为 `<root>/repos/<name>`。成员注册必须满足：路径位于 root/repos 内、不是 symlink；Git top-level 精确等于成员路径；Git common-dir 与 manifest `repo` 一致；当前分支与 manifest `branch` 一致。填充根 `work.json`，严格使用 `templates/work.json` 的 schema；不得在成员仓库重复保存总体状态。

Gitless 工作：创建根目录，不创建 Git 成员或 MR；写规范 `work.json` `{"version":1,"members":[]}`。两种工作都初始化 `SESSION.md`、`notes/`、可复用 `scripts/`、`.agent-tmp/` 和本 session 的 `SESSION-<session-id>.md`；脚本/产物分别放 `scripts/`（可复用）与 `.agent-tmp/`（临时）。所有会话文件都在 root，不在 Git 成员。根本身不初始化 Git；Gitless 无需 Git 命令或 Git 写入审批。Git 根运行 `worktree-work.py verify <root>`；若部分创建失败，保留现场并报告，不擅自回滚或删除。

只有全部预先批准的创建成功、manifest 完整后，回复根路径及**独立一行** `/move <root>`，告诉用户迁入后调用 `/work-continue`，然后**立即结束本次 `/work-start`；不得再调用任何工具推进任务实现**。用户尚未迁入时，不能凭绝对路径继续开发来跳过交接。若部分创建失败，保留现场并报告已创建成员，未经批准不得回滚或删除。

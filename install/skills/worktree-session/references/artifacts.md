# 临时占用与产物治理

本文件定义工作根里「什么必须留、什么随时可删、以及怎么删」。起因是一次实测：`~/develop` 的 12 个根在十几天里攒了 136G `.agent-tmp`，另有 85G 陈旧 bazel output base、166G 从未回收的构建输出。根因不是乱放，而是流程只在 `/work-end` 整根归档时才回收，而多数根永远走不到那儿。

## 两层临时区（新布局）

```
<root>/.agent-tmp/
├── scratch/    实验中间态：镜像、解包 rootfs、构建树、一次性脚本 → 随时可删
└── retained/   需要被归档或被后续 session 读取的小产物 → 归档时保留
```

- 旧根里的 `.agent-tmp/<任意名>/` 一律视为 legacy scratch，可直接回收。
- 判据：**下一个 session 是否需要读它**。需要 → `retained/` 或 `notes/`；不需要 → `scratch/`。
- 大产物（>1G 单文件、>5G 目录）默认不许进 `retained/`：把路径、大小、sha256 摘要和重建命令写进 `notes/`。

## 内置工具

`scripts/worktree-disk.py`，全部破坏性操作默认 dry-run，加 `--apply` 才执行。

| 子命令 | 用途 |
| --- | --- |
| `status <root> [--max-gb 5] [--days 7]` | 报 `.agent-tmp` 分层大小、逐项年龄、超龄项、root 属主数量、预算判定，本根从根外借用的 Git 对象库（解析 worktree gitfile 得到 common dir，按仓库给出 worktree 数与占用）与「根内 + 外部」合计，以及**成员内部**的 `.agent-tmp`（agent 把成员仓当 cwd 跑出来的，根预算看不见） |
| `members <root> [--json]` | 只读统计登记成员、已展开的 LFS、忽略/未跟踪文件与共享对象库，成员合计按 inode 去重 |
| `gc <root> [--days 7] [--nested] [--apply]` | 删超龄 scratch（含 legacy 平铺项），`retained/` 永不触碰。超龄项若是**仍存活**的 Git worktree 则跳过并打印 `git --git-dir=<repo> worktree remove --force <path>`（直接 `rm -rf` 会在裸仓留下 stale admin 记录）；gitdir 已消失的悬挂 worktree 按普通 scratch 删除。`--nested` 才处理成员内部的 `.agent-tmp`，默认不碰成员 |
| `dedupe <dir> [--min-mb 64] [--apply]` | 按 `(sha256, exec 位)` 把重复大文件硬链接成一份（仅用于可确认不可变的共享产物；硬链接内容会共同变化）。**跨 exec 位绝不互链**：git 只比较 exec 位，链了会让两侧都出现无法解释的假 `M` |
| `prune-dirs <dir> --keep N [--match GLOB] [--apply]` | 按 mtime 保留最新 N 个同名模式的文件/目录，其余删除 |
| `snapshot <src> <dst> [--apply]` | `rsync --link-dest` 做硬链接快照，替代 `cp -a` 整份复制 |
| `bazel [--days 7] [--apply]` | 删陈旧 bazel output base（有 bazel 运行则拒绝） |
| `selfcheck` | 内置断言：gc 不碰 retained、活 worktree 保留而悬挂项删除、无 `--nested` 不动成员而 `--nested` 只清成员 scratch、dedupe 只合并同内容且跨 exec 位不链、status 能报出根外对象库、prune 保留最新 N |

## 会话内规则

1. **每个关键节点跑 `status`**：`/work-continue` 开工时必跑一次，收尾前再跑一次。判定 `NEEDS CLEANUP` 时先清再继续。
2. **同一对比实验的变体放一个目录**：candidate / target / original-memory 这类 A/B 变体，只保留「结论所需」的变体，其余记录摘要到 `notes/`。实测单根四份 OTA 变体占 29.5G，属于常态而非异常。
3. **快照不用 `cp -a`**：任何「改之前先备份一份」的 16G rootfs，改用 `snapshot` 子命令；未变文件共享 inode，成本接近零。旧的 `.pre-<日期>` 目录式快照只在需要回滚时保留一份。
4. **共享构建区按保留策略清**：如 `workspace/.../orin_bsp/output`，`bundles` 只留最近 2 个，重复镜像用 `dedupe` 合成一份 inode。
5. **预算要算根外**：`status` 的 `.agent-tmp` 预算只覆盖本根；真正的大头常是根外裸仓（`~/workspace/miao/**/.repo/projects/*.git`，单个 app.git 可达 16G）与 `.repo/project-objects`。同一裸仓被多个根共用，删除前先看 `status` 报的 worktree 数，别把别的根的活工作树当垃圾。
6. **bazel 输出不留到下一个任务**：`/work-end` 完成收尾时跑一次 `bazel --apply`（或成员内 `bazel clean --expunge`）。15 个 base 曾堆到 85G，而这些 workspace 早已不存在。
7. **分析产物不进 `scratch/`**：抓取的 issue/MR 元数据、渲染出的 discussion 线程、复现笔记这类 Markdown/JSON 是证据，写进 `notes/` 并在 `SESSION.md` 索引一行；留在 `scratch/` 只等于排队等 gc 删掉。`scratch/` 只放构建树、镜像、一次性脚本和构建日志。实测一个根里 9 个 `n2-*.md` + `mr-meta-*.md` + `issue-*.json` 全是这类放错层的证据。
8. **`scratch/` 不放指向外部大树的符号链接**：`scratch/Linux_for_Tegra -> ~/workspace/.../Linux_for_Tegra` 这类指针曾让占用统计把外部 60G 算成本根 scratch（`entries()` 现已不跟随链接、gc 只删链接本身）。要复用外部树就用绝对路径或环境变量，不要建链接。
9. **新建成员立即去重，同仓最多 2 份**：`git worktree add` 完成后对新成员跑 `worktree-disk.py dedupe`（dry-run → `--apply`），否则每份各自物化 8.86G LFS（2026-11-26 实测 42 份 checkout 白占 125.8G）。建成员前用 `git -C <repo> worktree list | grep -c "$HOME/develop/"` 查同仓份数，达到 2 份就先摘最旧的（各自单独批准）。
10. **base 用最新 main，不要 shallow**：`fetch` 后解析 `<remote>/main` 当前 commit 写进 `baseSha`；`git worktree add` 没有 `--depth`，而共享裸库一旦浅化会让 `merge-base`/patch 归档/bisect 全部失效。省空间靠 `GIT_LFS_SKIP_SMUDGE=1` + `lfsMode: review` 与去重。

## 构建身份：禁止 root 写产物

以 root 跑的构建会在 `.agent-tmp`、rootfs 树里留下 root 属主文件，普通用户无法删除，导致「清不掉就再建一份」的积累。实测两次清理失败即由此产生（20556 个 root 属主子目录、368868 个 root 属主文件）。

- 容器构建加 `--user $(id -u):$(id -g)`；`sudo` 执行解包/脚本后立刻 `chown -R $(id -u):$(id -g) <目标>`。
- `status` 会直接报 root 属主数量并给出 `chown` 命令；出现即视为需要清理，不要放着。
- 确实需要 root 属主的结果（如 rootfs 内容），放到共享构建区，用 `sudo` 统一回收，不要留在工作根里。

## 归档边界

`/work-end` 归档 `.agent-tmp/retained/` 与根级会话文件、`notes/`、`scripts/`；`scratch/` 只有在明确确认排除后才省略。归档前跑 `status` 确认 `retained/` 里没有可重建的大件。

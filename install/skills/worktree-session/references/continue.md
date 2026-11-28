# /work-continue — 定位工作根并继续

## 解析目标

先识别 cwd 属于哪种布局：若在成员 Git top-level 下，向上解析其工作根；若 cwd 本身是工作根，直接采用。Git 工作根须通过只读 `scripts/worktree-work.py verify <root>`，成员解析以 `worktree-work.py list --root <root>` 为机器权威；Gitless 根须验证 SESSION/manifest/layout，不运行 `git -C <root>`。**禁止用 `omp worktree list` 扫描根成员**。参数按 root id/name、成员名、branch 或路径唯一匹配，多命中询问，不能猜。

旧平铺 worktree 继续支持：使用既有 `scripts/worktree-status.sh --sessions` 发现候选并逐项核对。不要为了新结构而自动迁移。目标不是 cwd 时提示 `/move <root>`；迁移前只用绝对路径。回复首行说明目标根及路径。

`/work-continue` 必须由用户在 `/move` 迁入后**另行调用**；agent 不得在 `/work-start` 建根后自行串接它。
接手新建工作根时，先从 `SESSION.md` 取出用户原始任务的全部条目，逐项初始化 todo，随后才开始实现。

## 读取与校验

工作根 `SESSION.md` 是唯一总体状态来源；先读它与存在的 `work.json`，再按需读 `notes/` 和自己的 `SESSION-<session-id>.md`。不写别人的 session 日志。Git 成员核对 manifest/path 约束、branch/base/baseSha、HEAD、`git status --porcelain`、MR 实时终态；Gitless 验证无 Git 成员且其 manifest 缺省或恰为 `{"version":1,"members":[]}`，不运行 Git 命令。任何非空畸形 manifest 都 fail closed、保留为 invalid entry，不自行修复。跨仓任务还需核对整体验收/验证状态。明确报告漂移，不静默修正。

若状态为 `paused`，先核实 SESSION 记录的冻结原因（CI、外部回复、设备等）是否已消失。仍阻塞则保持 paused，不继续。阻塞解除后将根状态更新为 `active`，并将对应 blocked todo 用 `todo_update` 解回 `open` 或 `in_progress`；只改本 work 对应条目，不手工调用 `todo_sync_omp`。写入 SESSION/todo 不代表授权任何 Git 写操作；Git 写入仍须对具体仓库和操作取得明确批准。

更新总体进度只写根 `SESSION.md`，不得在成员内复制整体状态；私有进度写本人日志。对旧平铺布局沿用旧 SESSION 作为该 work 的会话索引，直到批准迁移。召回相关 Stele wiki/claim、todo；对账后说明当前位置、上次验证结论、下一步，然后继续工作。每个关键节点更新根状态与本 session 日志。

## 占用自检（开工与收尾各一次）

开工对账后运行 `python3 scripts/worktree-disk.py status <root> --max-gb 5`。Git Work 另跑 `python3 scripts/worktree-disk.py members <root>`，收尾前复核。临时占用与成员占用分别统计。成员标记 `lfsMode: review` 时，构建前按目标补齐并验证资产。切分支时显式选择是否继续保留指针，单次创建时的环境变量不会沿用。

判定为 `NEEDS CLEANUP` 时先预览，再核对活跃消费者和需保留的资产：

- 超龄 `scratch/` 与 legacy 平铺项：`worktree-disk.py gc <root> --days 7` 先查看；确认后才用 `--apply`。`retained/` 不进入 GC 清单。
- 报告出现 root 属主条目：构建以 root 落盘所致，先 `chown -R $(id -u):$(id -g) <root>/.agent-tmp` 再清，并把根因（容器缺 `--user`）记进 `notes/`。
- 同一对比实验的多份变体占空间时，只保留结论所需变体，其余把路径、大小、重建命令写进 `notes/` 后删除。
- 细节规则见 `references/artifacts.md`；不要用 `cp -a` 做 rootfs 备份，改用 `worktree-disk.py snapshot`。
- 跨根盘点（本根之外也要看）：`python3 scripts/worktree-disk-sweep.py` 只读遍历每个根，逐根跑 `gc --nested` 的 dry-run 并汇总 `/tmp` 超龄构建副本；报告写 `~/.local/state/worktree-disk-sweep/latest.md`。它不删除任何东西。
- `/tmp` 下的构建副本（如 `*-contract.*`）：超过 3 天且 ≥1G 时，先确认源仍在对应根的 `artifacts/`（或可由脚本重建），再删除；这类目录不归任何根，`gc` 看不到。

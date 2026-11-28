# /work-end — 多仓收尾、归档与清理

## 选定范围与模式

cwd 在新工作根或其成员内时，Git 根先 `scripts/worktree-work.py verify <root>`，再读取根 `SESSION.md`、manifest 和所有成员；Gitless 根校验 SESSION 与 manifest（可缺省或恰为 `{"version":1,"members":[]}`），不得运行 `git -C <root>`。root 是唯一总体状态记录。否则优先用 `worktree-work.py list --root <root>` / `verify` 定位新结构，旧平铺会话仍用 `worktree-status.sh --sessions` 发现。多个候选必须询问。不得调用 `omp worktree clear`。

先明确本次是 **pause（冻结）** 还是 **完成收尾/清理**。Pause 不是完成：无需 MR 到终态，也无需通过 combined validation；不移除任何成员、不清理 root。记录 Git 成员的 dirty/未完成状态（Gitless 不适用）、阻塞原因和恢复条件，在根 `SESSION.md` 记 `paused`，相关 todo 置 `blocked`，保留工作根和所有数据。不得因 pause 强行归档或删 worktree。

Git 工作完成收尾才适用 Git 门槛：运行各成员所需验证并完成**跨成员 combined validation**；对每一个 manifest MR 查询权威实时状态，所有必需 MR 均须到达终态，且若完成要求合入则全部确认 merged。逐成员检查 `git status --porcelain`，核清所有 dirty/未提交后续工作。Gitless 工作以 SESSION 中可观察的验收标准判断完成，不要求 MR、Git dirty 检查或 combined validation；其验证结果须记录。任何适用的验证未过、MR 未终态或工作区未核清，不能判定完成或删除。

知识沉淀沿用本技能的 note/Stele claim/wiki/todo 规则；总体收口写根 `SESSION.md`，逐 session 日志写根 `SESSION-<session-id>.md`。不得将整体状态复制进成员仓库。

## 临时占用与缓存回收（归档前必做）

归档前先做一次占用收口，避免把临时数据带进归档：

1. `python3 scripts/worktree-disk.py status <root> --max-gb 5`，把 `retained/` 中需要留的产物确认一遍。
2. `worktree-disk.py gc <root> --days 0` 预览 `scratch/` 和旧平铺项，确认可重建且无活跃消费者，获批后才能应用；保留 `retained/`。
3. 出现 root 属主条目先 `chown -R $(id -u):$(id -g)`，否则删除会失败并留下残迹。
4. 该 work 用过 bazel 时运行 `worktree-disk.py bazel --days 7 --apply`（或有 bazel 运行之外的成员内 `bazel clean --expunge`），不留 output base。
5. 共享构建区（多根复用的 `output`/`bsp`）按保留策略收口：`prune-dirs ... --keep 2`、重复大文件 `dedupe --apply`。
6. 在根 `SESSION.md` 记录本次收口结果（清理量、保留的 `retained/` 内容、共享区保留策略）。

## 完成后的归档与 Git worktree 移除

只有已确认完成且决定清理时，先把**整个工作根**（如存在的 `work.json`、`SESSION.md`、所有 session 日志、`notes/`、可复用 `scripts/`、`.agent-tmp/retained/` 及必要产物）归档到 `~/develop` 之外，验证拷贝、checksum 与 manifest 完整性后再考虑清理；Gitless 无需 Git/MR，也可不依赖 manifest。任一复制、checksum 或 manifest 检查失败即停止，保留所有内容；畸形非空 manifest 仍显示为 invalid entry 并阻止清理。

Git 成员移除必须逐仓取得用户对明确操作的单独批准；归档后列出每成员绝对路径、common-dir、分支、MR 终态、dirty 检查与拟执行命令。获批后逐个执行并核实；有脏内容不使用 `--force`，除非用户明确批准丢弃并已完成备份。Gitless 没有成员移除步骤。只有成员均安全移除（若有）且根归档确认后，根目录删除仍需单独明确批准。不得自动删除根，不得运行 `omp worktree clear`。

新工作根使用 `python3 scripts/worktree-archive-root.py create <root> <archive-dir>`，成功后运行 `python3 scripts/worktree-archive-root.py verify <archive-dir>`。目录必须是新路径。完整归档保留根内硬链接。需要排除已确认可重建且无人使用的 `scratch/` 时，明确选择 `--exclude-scratch`。

若要释放占用大的检出，可逐个明确选择 `--rebuild-member <name> --confirmed-idle`。脚本要求成员干净，检查已记录的分支/提交仍可从外部 Git 对象库读取，并校验当前已展开的 LFS 对象在外部缓存中的 SHA-256。被 Git 忽略的文件随归档保存。`archive.json` 记录精确提交、原分支、LFS 路径和归档校验和。该归档依赖外部 Git/LFS 对象继续可用，校验后仍应保留分支和对象来源。完整归档里的 `.git` 文件是原目录的链接记录，恢复时须按登记重连 Git 工作树。

重建验证时，先从记录的 common-dir 以精确提交创建隔离工作树，保留 LFS 指针，再从本地缓存为 `lfsPayloads` 记录的路径恢复文件。随后解包已验证的 `work.tar` 叠加会话资料、忽略文件和其他根级文件。恢复目标应为空白，分支已变化时用精确提交做恢复核对，勿重置现有分支。创建或重连工作树属于单独的 Git 写操作。

旧平铺结构继续使用 `worktree-archive.sh` 保存会话资料；该脚本的 `verify: OK` 仅覆盖实际复制的文件。

报告：pause 报告阻塞条件、遗留状态和恢复入口；完成收尾报告适用的验收/验证证据、Git 成员 MR/dirty 结果（若有）、归档位置/校验结果及尚未执行的删除。
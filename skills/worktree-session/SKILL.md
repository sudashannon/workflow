---
name: worktree-session
description: Use for starting, continuing, reviewing, and ending worktree sessions, including multi-repository work roots.
---

# Worktree session

New members are created with native `git worktree add`; membership discovery and
verification use the read-only `scripts/worktree-work.py`. The workflow has no
per-work OMP dependency. If OMP's current disposable `worktree.base` is still
`~/develop`, first complete a one-time safety isolation moving it to `~/.omp/wt`:
the depth-3 member directories under `~/develop/<id>/repos/` could otherwise be
misclassified as stray/clear targets. This is an environment safety prerequisite,
not a per-work setup step; do not change configuration without approval. Legacy
flat sessions remain discoverable. Before migration, quiesce active sessions;
perform each Git write only with its specific scoped approval.

New work is one non-Git **work root** at `~/develop/<id>/`, with Git worktrees at
`repos/<name>/` when the task needs repository changes. For pure ops, research, or
scripts, `/work-start` creates a Gitless root: root `SESSION.md`, no `.git`, and
canonical `work.json` exactly `{"version":1,"members":[]}` (legacy roots may omit
it); no Git member or MR is required. Do not initialize Git just to fit the
workflow.

Every root uses the same lifecycle: `SESSION.md` (overall state),
`SESSION-<session-id>.md` (private per-session log; new top-level logs use full session id, legacy logs kept as-is, ownership per `skill://subagent-reliable-execution`), `notes/`, reusable `scripts/`, and
`.agent-tmp/` split into `scratch/` (throw-away; GC-able at any time) and
`retained/` (small products that must survive and get archived). `work.json`
records Git membership when present. Preview eligible scratch with `scripts/worktree-disk.py gc <root>` and review consumers before applying cleanup (add `--nested` to reach `.agent-tmp` directories agents left inside members): gc skips a stale entry that is still a live Git worktree and prints the `git worktree remove` that owns it, and deletes only entries whose gitdir is already gone. See
`references/artifacts.md` for the artifact and disk-budget rules.
Do not duplicate overall state in member repositories. Root is not a Git
repository: every Git command must use `git -C <root>/repos/<name>` (or the
verified member path); never run `git -C <root>` for Gitless.

Git roots use the version-1 manifest schema shown in `templates/work.json`;
Gitless has an empty-members manifest. A legacy Gitless root may omit it only
when `repos/` is absent or empty. Malformed or inconsistent nonempty manifests
fail closed, remain visible as invalid entries, and block cleanup; never repair
them implicitly.

Read-only machine membership is `scripts/worktree-work.py list --root <dir> [--fast]` and `verify <root>`; root is `.root`, and Entry `paths` may start with the non-Git root followed by member paths; `.members` carries per-Git facts. Gitless entries display branch/dirty as not applicable (`-`) and worktrees as `0`; these are not claims of clean Git state. Never use `omp worktree list` to enumerate new roots. Legacy flat sessions use `scripts/worktree-status.sh` until migrated. Never call `omp worktree clear`.

Listing performance: new work roots are collected with at most eight concurrent
root scans; output order stays deterministic and errors remain per-root invalid
entries. `/work-list` and `/work-select` await an asynchronous child process,
so a full refresh does not block the JavaScript event loop. The existing 60-second
JSON cache and `--refresh`/`--fast` semantics are unchanged; default dirty counts
still include untracked files. Parallel scans do not guarantee cold-disk latency.

## Commands

- `/work-start`: **仅建根与交接，不执行任务本身**。决定是否需要 Git，计划并取得每项 Git 写入的明确批准，创建并验证 work 根、manifest 与根级会话文件；任务实现/验收条目只记入 SESSION.md。输出独立一行 `/move <root>` 后立即结束，**不移植 diff、不编辑任务源码、不运行目标构建/测试、不自行接 `/work-continue`**。Gitless 根同样在交接处停止；任务执行待用户实际 `/move` 并另行调用 `/work-continue`。建成员后必须跑一次 `worktree-disk.py dedupe`（或把跳过原因写入 SESSION）；同一仓库在 `~/develop` 内最多保留 2 份 checkout；`base` 用 `fetch` 后的最新 main，禁止对共享裸库做 shallow（详见 `references/start.md`）。纯审阅默认不建成员（`git --git-dir` 读 `show/diff`）；确需目录时用 `GIT_LFS_SKIP_SMUDGE=1` + `lfsMode: review` + `sparse-checkout set --cone <被审子系统>`，构建成员禁用 sparse。
- `/work-continue`: resolve cwd at root or member, validate manifest and every Git member; for Gitless roots validate layout without running Git commands, then read root `SESSION.md`. Always report root disk pressure — `.agent-tmp` size, stale `scratch/` entries, root-owned leftovers, and the Git object stores the root borrows from outside itself (the `.agent-tmp` budget alone misses the bulk) — with `python3 scripts/worktree-disk.py status <root>`. Measure registered Git checkouts separately with `python3 scripts/worktree-disk.py members <root>`. 报告不是终点：状态报 `NEEDS CLEANUP` 时必须把 `python3 scripts/worktree-disk.py gc <root> --days 7 --nested` 的预览清单原样交给用户，`--apply` 仅在明确批准后执行（默认不删）。跨根盘点用只读 `python3 scripts/worktree-disk-sweep.py`（逐根 dry-run 汇总 + `/tmp` 超龄构建副本）。Legacy flat sessions remain supported.
- `/work-review`: read-only audit across all Git members; Gitless roots validate metadata and SESSION state without Git commands.
- `/work-end`: Git work requires applicable member checks, combined validation, required MRs terminal, and every member clean. Gitless completion follows observable acceptance criteria and its recorded verification, not MR merge. Both use the same state, knowledge, and archive lifecycle. Archive and verify the whole root; Gitless skips Git/MR/dirty/member-removal steps. Git member removal and root deletion each require separate explicit approval; Gitless root deletion is also separate. Invalid manifests block cleanup. Pause preserves the root and data and does not require MR/combined validation.
- `/work-find`: 只读查找其他 work 的备忘、脚本和资产位置，使用 `skill://finding-work-assets`。默认搜 SESSION/notes/scripts，私有日志、scratch 名称和归档显式开启；不运行 Git 状态扫描，不执行或修改命中资产。L3 工程知识另查 Stele，搜索命中不是状态校验或操作许可。
- 系统终端 `work-find [关键词]`：直接显示 work 列表，输入序号后切到工作根并打开新的 OMP 会话；Bash 加载 `~/.bash_aliases` 后，退出 OMP 仍留在该根。不自动执行 `/work-continue`。高级资料检索保留在 OMP `/work-find` 中。


**Legacy conversion**: `python3 scripts/worktree-migrate.py plan <old> --member <name>` is read-only.
The one-hop destination is `~/develop/<old-name>-work/repos/<name>` (the old Git path is not reused).
`apply` first archives the old session, prepares the new root index/manifest, then runs one
`git worktree move`, transfers session logs/notes/scripts into the root, and verifies HEAD,
member Git metadata, and the new manifest. It requires `--confirmed-idle` **after the user
has quiesced every session/service using old or absolute paths**; it refuses known process
holders and symlink aliases. A missing old state also requires an explicitly selected
`--state active|paused|delivered|merged|abandoned`. Never infer quiescence from a clean
`git status`: another OMP session may use absolute paths from a different cwd. On failure,
keep the verified archive and both paths intact; do not retry or delete blindly.

**Every Git write is separately approved per repository and operation**: worktree add/remove, branch creation, fetch/pull, commit, push, rebase, merge, etc. Approval for one does not extend to unlisted operations. “确认/好的” alone is not approval. No automatic cleanup permission. Do not write credentials or customer data.

## Work/session knowledge layers

Keep work-local collaboration separate from durable, searchable knowledge:

| Layer | Location | Purpose / access |
|---|---|---|
| L0 index | root `SESSION.md` | Thin overall goal, state, progress, acceptance, and pointers; keep concise (about 120 lines max). |
| L1 shared notes | root `notes/<topic>.md` | Evidence, working conclusions and context useful to any session in this work; index each page in L0. |
| Reusable assets | root `scripts/` | Scripts retained as useful work products. Temporary scripts and build outputs belong only in `.agent-tmp/scratch/`; anything a later session must still read goes to `.agent-tmp/retained/`, `notes/`, or `scripts/`. |
| L2 private log | root `SESSION-<session-id>.md` | Append-only log written only by its owning top-level session (full session id for new logs; legacy logs kept as-is); other logs are read-only. |
| L3 durable knowledge | Stele claims/wiki | Reusable, evidenced project and cross-project facts; select an existing registered workspace. |

Do not make `notes/` a substitute for stele or duplicate a claim's conclusion in notes; notes retain evidence and point to the authoritative claim. Stele claims require a registered workspace and evidence; code in a worktree may not yet be visible at the registered checkout, so prefer `session://<session-id>` evidence until the code is present there. If workspace is unregistered, do not invent an alias or write a claim; state that promotion is pending. Search before writing to avoid duplicate claims. Never write credentials, secrets, or customer data to any layer.

Placement: session-only details → L2; shared but work-specific evidence → L1 + one L0 pointer; reusable one-sentence fact with evidence → L3 claim + claim id pointer in L0/L1; verified cross-project environment fact → Stele claim with evidence in an existing registered workspace; if none is suitable, leave promotion pending without inventing an alias; reusable procedure → skill. Cross-session todo must be explicitly written with the workspace alias; worktree cwd may not auto-sync. Do not manually call `todo_sync_omp`.

**Reading order for continue:** root `SESSION.md`; relevant global claims/context; only indexed relevant `notes/`; own `SESSION-<session-id>.md` (create from the existing session-log template if absent; reuse existing owned legacy log without renaming); read others' logs only when needed to understand a past decision, never edit them. Keep L0 changes small; shared knowledge goes in L1, not another session's private log. Use actual `date` output for timestamps.

## State and end conditions
Overall state belongs only in root `SESSION.md`; member-specific base/branch/MR membership belongs in `work.json`. Gitless roots use the same state vocabulary, claim/wiki/todo, verification, pause/resume, and archive lifecycle. Keep state among `active`, `paused`, `delivered`, `merged`, `archived`, `abandoned`, with a truthful timestamp and next action. Git completion requires every required MR terminal, per-member dirty/unfinished work review, and combined validation. Gitless completion is judged by observable acceptance criteria and recorded verification; MR/dirty/member-removal steps do not apply. `/work-end pause` is allowed while applicable MR or validation remains outstanding: document blockers, freeze todo as blocked, retain the entire root. On resume verify blocker resolution, restore active state, and unblock associated todo.

For completed/abandoned work, archive the **whole root** outside `~/develop`, including the manifest if present, root session files, `notes/`, reusable `scripts/`, and `.agent-tmp/retained/`. Use `scripts/worktree-archive-root.py create` and `verify` for registered roots, with explicit choices for scratch and reconstructable Git members (see `references/end.md`). Verify archive integrity and reconstruction sources before cleanup. Gitless archives do not require Git members or MR. Invalid manifests remain visible and block cleanup. Each Git member `worktree remove` needs separate explicit approval; never force-remove without explicit discard approval and verified backup. Root deletion always requires separate explicit approval after archive verification. Never run `omp worktree clear`; do not delete symlinks, independent clones, or any directory serving as another live worktree's main repository. If archive verification fails, preserve the root and stop.

Worktree end does not replace `skill://push-and-mr`; pushing/MR actions also require explicit approval. Legacy flat worktrees remain supported and must not be migrated or deleted implicitly.

## Templates and references

Templates: `templates/SESSION.md` (root overall index), `templates/work.json` (exact manifest). Details: `references/start.md`, `continue.md`, `end.md`, `review.md`, `artifacts.md` (temp-space lifecycle, variant pruning, snapshots, bazel bases, build ownership). The root is not Git; use `git -C <root>/repos/<name>` for all member operations.

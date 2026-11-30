# worktree-session

**One directory per piece of work, outside git, with git checkouts inside it.**

This skill is the agent-facing half of the workflow that the [Works panel](../../README.md) shows: an index in `SESSION.md`, one native `git worktree` per repository touched, and scripts that keep the disk honest. Nothing here depends on a specific agent runtime; the scripts are plain Python 3 and Bash.

```
~/develop/<id>/                 ← the work root; NOT a git repository
├── SESSION.md                  ← the only overall state (goal, state, current, next, acceptance)
├── SESSION-<session-id>.md     ← one session's private, append-only log
├── notes/<topic>.md            ← shared evidence, indexed from SESSION.md
├── scripts/                    ← reusable scripts kept as products
├── .agent-tmp/{scratch,retained}/   ← ephemeral scratch / products that survive archiving
├── work.json                   ← version 1: members[] with repo, branch, base, baseSha, mr
└── repos/<name>/               ← native git worktrees (one per repository you change)
```

## Install

Usually you do not install this on its own — the panel repo's `install.sh` does it:

```bash
cd ~/develop/herdr-workflow && ./install.sh
```

Manual install (any agent that reads `~/.agents/skills`):

```bash
cp -a skills/worktree-session ~/.agents/skills/worktree-session
# Claude Code reads the same folders through symlinks:
ln -sfn ../../.agents/skills/worktree-session ~/.claude/skills/worktree-session
```

No dependencies beyond `git`, `python3` and `bash`. Every script runs read-only unless you pass `--apply` (or the documented confirmation flag).

## The commands

| Command | What it does |
|---|---|
| `/work-start` | Decides Git vs Gitless, plans the members (repo, branch, base + 40-char `baseSha`, MR), creates and verifies the root, then stops with one `/move <root>` line. It never implements the task. |
| `/work-continue` | Resolves the root, validates the manifest and every member (HEAD, branch, dirty, MR state), reads `SESSION.md`, reports disk pressure, then works. |
| `/work-review` | Read-only audit across all members; Gitless roots are checked without git commands. |
| `/work-end` | Requires required MRs terminal, per-member checks and combined validation; archives the whole root before anything is removed. `pause` keeps everything. |
| `/work-find` | Finds memos, scripts and assets across other work roots (see `skill://finding-work-assets`). |

Two shapes are legal and neither is a fallback for the other:

- **Git root** — the task changes repositories, so each one becomes a member at `repos/<name>` via `git -C <repo> worktree add`.
- **Gitless root** — pure ops, research or scripting: no members, no git commands, `work.json` is exactly `{"version":1,"members":[]}`. The root is never `git init`-ed.

## What is in here

| Path | Role |
|---|---|
| `SKILL.md` | The agent entry point: rules, command summaries, knowledge layers (L0 `SESSION.md` → L1 `notes/` → L2 private log → L3 Stele claims). |
| `references/start.md` | Building a root: member planning, approval list, review-mode checkouts, the post-create rules (dedupe, at most two checkouts per repo, freshest `main`, no shallow). |
| `references/continue.md` | Resuming: validation, the occupancy check, `gc` preview before any deletion. |
| `references/end.md` | Finishing: archive-then-remove, what a member or root deletion needs. |
| `references/review.md` | The read-only audit checklist. |
| `references/artifacts.md` | Artifact governance: what must be kept, what may be deleted, the git-identity rule (never build as root), and the disk tool verb table. |
| `templates/SESSION.md`, `SESSION-session.md`, `note.md`, `work.json` | The exact shapes used by the commands. `work.json` is `{"version":1,"members":[...]}` with `name`, `path`, `repo`, `branch`, `base`, `baseSha`, `mr`. |

## Scripts

All read-only unless stated; every destructive action is dry-run first and needs `--apply` (or an explicit flag).

| Script | Purpose |
|---|---|
| `worktree-work.py list --root ~/develop [--fast]` / `verify <root>` | Machine-authoritative inventory of roots and members (JSON). This is what the panel reads through the cache. |
| `worktree-status.sh [--json] [--sessions] [--fast] [--refresh]` | Human/JSON inventory across new roots and legacy flat worktrees, with a 60-second file cache. |
| `worktree-disk.py status <root> [--max-gb 5]` | Disk report: `.agent-tmp` budget, stale entries, root-owned leftovers, borrowed object stores, and a `verdict` (`ok` / `NEEDS CLEANUP`). |
| `worktree-disk.py gc <root> [--days 7] [--nested] [--apply]` | Deletes stale scratch (legacy flat entries and `scratch/`); `retained/` is never touched; live worktrees are skipped with the exact `git worktree remove` command. |
| `worktree-disk.py dedupe <dir> [--min-mb 64] [--apply]` | Hard-links identical files grouped by `(sha256, exec bit)` — never across differing exec bits, which is what produces bogus `M` entries. |
| `worktree-disk.py members <root> [--json]` / `prune-dirs` / `snapshot` / `bazel` / `selfcheck` | Checkout + shared-object accounting, keep-newest-N pruning, `rsync --link-dest` snapshots (instead of `cp -a`), stale bazel output bases, and the tool's own assertions. |
| `worktree-disk-sweep.py` | Read-only cross-root sweep: per-root reclaimable scratch plus stale `/tmp` build copies; writes `~/.local/state/worktree-disk-sweep/latest.md`. Safe to run from a timer. |
| `worktree-archive.sh <root> [archive-root] [--with-products]` | Copies the session layer (logs, notes, text scripts) out of a root before removal; never deletes. |
| `worktree-archive-root.py` | Verified archive of a whole root (checksums, manifest); never removes a member. |
| `worktree-migrate.py plan|apply <old> --member <name>` | One-hop migration of a legacy flat worktree into a work root; `apply` requires `--confirmed-idle`. |
| `worktree_members.py` | Read-only sizing/archiving helpers used by the archive scripts. |

Typical hygiene loop for one root:

```bash
python3 scripts/worktree-disk.py status  ~/develop/<root> --max-gb 5
python3 scripts/worktree-disk.py gc      ~/develop/<root> --days 7 --nested          # preview
python3 scripts/worktree-disk.py gc      ~/develop/<root> --days 7 --nested --apply  # after approval
python3 scripts/worktree-disk.py members ~/develop/<root>
```

## Rules that matter

- **Every git write is approved per repository and per operation** (`worktree add/remove`, branch creation, fetch/pull, commit, push, rebase). "OK" is not approval; one approval never covers an unlisted operation. Member removal and root deletion each need their own approval.
- **The root is never a git repository** — always `git -C <root>/repos/<name> …`. Native `git worktree` only; never `omp worktree list` / `omp worktree clear`.
- **Archive before removing.** An unverified archive blocks deletion; an invalid `work.json` fails closed.
- **At most two checkouts per repository** in `~/develop`; a third has no marginal disk benefit and belongs in the cleanup list.
- **Base is the freshest `main`** (`fetch`, record `baseSha`); never make the shared bare repos shallow — patch archiving, `merge-base` and bisect need real history.
- **Review without a checkout first** (`git --git-dir <repo> show/diff`); if a directory is needed, `GIT_LFS_SKIP_SMUDGE=1` + `"lfsMode": "review"` + a cone `sparse-checkout`. Build members keep a full checkout.
- **Never build as root** into a work root; root-owned files cannot be cleaned by the owning user, and the disk report flags them.

## How the Works panel uses it

The panel shells out to this skill rather than re-implementing anything:

| Panel element | Source |
|---|---|
| Work list, goal/current/next, members | `worktree-status.sh --json` (cached `worktree-work.py list --root ~/develop`) |
| `待清理` group and per-row size | `worktree-disk-sweep.py` report |
| `磁盘` block, `NEEDS CLEANUP` | `worktree-disk.py status <root> --max-gb 5` |
| Hard-link badge | a daily watcher over the same roots |

## License

Part of the [herdr-workflow](../../README.md) repository, Apache-2.0.

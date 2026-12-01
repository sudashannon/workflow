# Herdr Workflow

**A workspace panel for [Herdr](https://herdr.dev): every work root under `~/develop`, its state, its disk bill, and its `SESSION.md` — one click away.**

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Herdr](https://img.shields.io/badge/herdr--app-%E2%89%A5%200.1.18-6c5ce7)](https://herdr.dev)
[![Platform](https://img.shields.io/badge/platform-WSL%20%2F%20Linux-2e7d32)](#requirements)
[![Herdr layouts](https://img.shields.io/badge/herdr.dev-layouts-ab7748)](https://herdr.dev/layouts)

[中文说明](docs/README.zh-CN.md)

<img src="docs/hero.png" width="720" alt="Illustration: a terminal workspace with a work-list sidebar">

<sub>Illustration of the idea. The screenshot below is the real panel.</sub>

<img src="preview.png" width="430" alt="The Works panel: cleanup group, work list, disk verdict, goal/current/next, members">

Herdr gives you spaces, tabs and panes over terminals — but nothing that answers *"which work roots do I have, which one needs cleanup, and what was I doing in it?"*. This layout adds that: a **Works** panel in the right dock, next to `Files` and `Changes`, plus a **Files** panel that renders Markdown instead of showing its source.

It is built for the `worktree-session` workflow (work roots at `~/develop/<id>/` with `SESSION.md`, `notes/`, `repos/`), and ships that skill in the same repo so one installer sets both up.

## Features

- **Inventory of every work root** — name, state, idle days, dirty files, checkout count, goal; refreshed every 60s from a cached scan.
- **Cleanup triage** — works with reclaimable scratch are grouped at the top (`待清理 · N`) with their size; the selected work shows a live disk verdict (`.agent-tmp`, `合计`, `NEEDS CLEANUP`, stale and root-owned counts).
- **Read `SESSION.md` in place** — click a row and the panel renders the Markdown (headings, lists, tables, links, inline code) with `TextView.markdown`; no extra tab, no pager.
- **Jump out when you need to** — double-click opens a terminal in that work root; members and the work root open a Files tree at that checkout; `o` opens the document in `glow` when you prefer a pager.
- **Markdown-aware Files panel** — the dock's `Files` tab renders `.md` as a document and still uses the syntax-highlighted editor for everything else.
- **Keyboard-first** — `j/k`, `g/G`, `enter`, `o`, `f`, `/`, `d`, `r`, `esc`; typing in the filter never triggers shortcuts.
- **Read-only** — the panel never runs a git write, `gc --apply`, or deletes anything.

## The workflow behind it

The panel exists because of one convention: **one directory per piece of work**, outside git, with git checkouts inside it. This repo ships that convention as the `worktree-session` skill (installed by `install.sh`), and the panel is a window onto it.

### A work root

```mermaid
graph TD
  R["~/develop/<id>/  (not a git repository)"]
  R --> S["SESSION.md — the only overall state: goal, state, current, next, acceptance"]
  R --> P["SESSION-<session-id>.md — private, append-only log of one session"]
  R --> N["notes/<topic>.md — shared evidence, indexed from SESSION.md"]
  R --> X["scripts/ — reusable scripts kept as products"]
  R --> T[".agent-tmp/{scratch,retained} — ephemeral by definition"]
  R --> W["work.json — version 1 manifest: members, branches, base, MR"]
  R --> G["repos/<name>/ — native git worktrees, one per touched repository"]
  G --> O["shared object store (the repo's own .git), never copied per root"]
```

- **`SESSION.md` is the source of truth** for state (`active`, `paused`, `delivered`, `merged`, `archived`, `abandoned`) and for what the panel shows as goal / current / next.
- **Members are plain `git worktree`s** created with `git -C <repo> worktree add`; the root itself is never a git repository, and the workflow never uses `omp worktree` commands.
- **Gitless roots** are the default for pure ops, research or scripts: no members, no git commands, `work.json` is exactly `{"version":1,"members":[]}`. "Do not initialise git just to fit the workflow" is a rule, not a preference.
- **Two temporary layers**: `scratch/` is throwaway (build trees, images, one-off scripts) and `retained/` survives archiving; evidence belongs in `notes/`, not in either.

### Lifecycle

| Command | What it guarantees |
|---|---|
| `/work-start` | Builds and verifies the root and manifest, then hands off with a single `/move <root>` line and stops — no implementation, no diff porting |
| `/work-continue` | Resolves the root, validates the manifest and every member (branch, base, HEAD, dirty, MR state), reads `SESSION.md`, reports disk pressure, then continues |
| `/work-review` | Read-only audit across all members; Gitless roots are validated without git commands |
| `/work-end` | Requires required MRs terminal, per-member checks and combined validation; archives the **whole root** before anything is removed; `pause` keeps everything |

### Rules the panel assumes

- **Every git write is separately approved** per repository and per operation (`worktree add/remove`, branch, fetch, commit, push, rebase); a bare "确认" is not approval, and one approval never covers an unlisted operation.
- **Disk is budgeted, not ignored**: `worktree-disk.py status` (5 GB budget, verdict), `gc --days 7` (stale scratch only; `retained/` never), `dedupe` (hard-links identical blobs grouped by `(sha256, exec bit)`), `members` (checkout + shared object accounting), plus a weekly cross-root sweep and a daily hard-link watcher.
- **At most two checkouts per repository** in `~/develop`; a third has no marginal benefit because LFS blobs and identical text can be shared, and the panel's `待清理` group is where the leftovers surface.
- **Review without a checkout first**: read `git --git-dir <repo> show/diff`; only if a directory is needed, create one with `GIT_LFS_SKIP_SMUDGE=1` + `"lfsMode": "review"` + a cone `sparse-checkout` of the subsystem under review. Build members keep a full checkout and never sparse.
- **Base is the freshest `main`** (`fetch` first, record the 40-char `baseSha`); the shared bare repos are never made shallow, because patch archiving, `merge-base` and bisect all depend on real history.

### Why the panel mirrors it

| Panel element | Workflow fact it comes from |
|---|---|
| One row per work | One root per piece of work under `~/develop` |
| `state · idle · dirty · worktrees` | `SESSION.md` state + member git status |
| `待清理 · N` grouping and per-row size | The weekly sweep's stale-scratch report |
| `磁盘` block and `NEEDS CLEANUP` | `worktree-disk.py status` (budget, stale, root-owned, dangling worktrees) |
| Member table | `work.json` members (name, branch, dirty) |
| `SESSION.md` rendering | The root's L0 index, read as Markdown |

The skill's details live in [`install/skills/worktree-session/`](install/skills/worktree-session/README.md) — `SKILL.md` for agents, `references/` for each command's rules, `scripts/` for the tools the panel shells out to, `templates/` for the exact `SESSION.md` / `work.json` shapes.

## Requirements

| | |
|---|---|
| Herdr app | `herdr-app ≥ 0.1.18` on **Windows**, with terminals in `herdr-core` (WSL) |
| Shell | WSL (Ubuntu 22.04 tested); the panel calls `wsl.exe -d Ubuntu-22.04` |
| Tools | `git`, `python3`, `glow` (only for `o`), plus the bundled `worktree-session` scripts |
| Layout | the cloned `main-work` layout — Herdr rewrites its own layouts on every start |

Windows-native and macOS are not supported by this revision; see [Limitations](#limitations).

## Quick start

```bash
git clone https://github.com/sudashannon/workflow.git ~/develop/herdr-workflow
cd ~/develop/herdr-workflow
./install.sh
```

`install.sh` is idempotent and backs up everything it replaces (`*.bak-<timestamp>`):

1. copies `mods/{work-panel,tabs-work,files-md}` into `<herdr-app home>/mods/`;
2. copies `layouts/main-work.json` into `<herdr-app home>/layouts/`;
3. installs `install/skills/{worktree-session,herdr-messaging}` into `~/.agents/skills/` and links them from `~/.claude/skills/` for Claude Code.

Then **restart the window** so Herdr re-reads the layout (terminals live in `herdr-core` and survive):

```bash
herdr-app do window.close
herdr-app
```

The top-right row now shows `Files`, `Changes`, `Works`. The command palette (`Ctrl+P`) also lists “Work 面板” to open the panel as an overlay.

<details>
<summary>Manual install (no script)</summary>

Copy the three mod folders and `layouts/main-work.json` into your herdr-app home yourself; the app home is `%USERPROFILE%\.config\herdr-app` (WSL: `/mnt/c/Users/<you>/.config/herdr-app`). Do not edit Herdr's own `mods/files`, `mods/tabs` or `layouts/main.json` — they are replaced on every start.
</details>

## Usage

| Input | Action |
|---|---|
| `j` / `k`, `↓` / `↑` | Move the selection |
| `g` / `G` | First / last work |
| Click a row, `enter` | Select and render that work's `SESSION.md` in the panel |
| Double-click a row | Open a terminal tab in that work root (`sh: <work>`) |
| `o` | Open the same document in a tab through `glow -p` |
| `f` | Focus the terminal whose cwd is inside that work |
| `/` | Focus the filter (letters type, no shortcuts fire; `esc` leaves) |
| `!` | Show only the cleanup group (toggle) |
| `i` | Show only invalid roots (toggle) |
| `s` | Cycle the sort: 最近 → 体积 → 名称 → 状态 |
| `z` | Cycle density: auto (其他/无效 compact) → all compact → all cards |
| `d` | Re-read the disk status of the selection |
| `r` | Re-read the inventory cache (also every 60 s) |
| `R` | Rebuild the inventory cache (`worktree-status.sh --json --refresh`, ~4 min); also happens by itself once the cache is a day old |
| `esc` / `h` (document view) | Back to the list |
| Click a member row / `打开 work 目录` | Open a `files-md` tab rooted at that checkout / work root |

The filter matches `name`, `branch`, `state` and `kind` first; only when nothing matches does it search `goal` / `current` / `next` and label the result `· 内容匹配`. `esc` clears the text, then the `!` / `i` mode.

The header shows how old the inventory cache is (`清单 3m`) and turns it into a red `清单已旧` chip after a day; `R` rebuilds it while the current rows stay on screen. Each card shows a status dot, the name, a `↺` reclaimable-size pill, a state pill, an `open` marker when a pane's cwd is already inside that root, the non-default facts (`branch` unless `main`, age, worktree count above one), the dirty count, and one line of `goal` (or `current`). Invalid roots collapse to one dim row; the detail block adds per-member dirty counts and a `notes` / `sessions` pair that opens them.

## How it works

```mermaid
graph LR
  P["Works panel<br/>mods/work-panel (JS)"] -->|exec wsl.exe| C["~/.cache/omp-worktree-session/list-*.json<br/>(worktree-status.sh, 60s TTL)"]
  P -->|exec wsl.exe| D["worktree-disk.py status &lt;root&gt;<br/>--max-gb 5"]
  P -->|exec wsl.exe| H["worktree-disk-sweep/latest.md<br/>hardlink-watch/latest.md"]
  P -->|tab.new| T["terminal / files-md / glow tabs"]
  P -->|pane.focus| W["existing pane"]
```

- **Inventory** comes from the `worktree-session` skill: `worktree-work.py list --root ~/develop`, merged and cached for 60s by `worktree-status.sh`. A cold scan takes ~4 minutes; the panel is cache-first and never blocks the UI.
- **Disk verdict** is `worktree-disk.py status <root> --max-gb 5`, fetched for the selected work only, cached 10 minutes per root.
- **Health badges** read the weekly sweep report and the daily hard-link watcher reports.
- **Rendering** uses `TextView.markdown(id, text).scrollable().selectable()` from `gpui-base`.
- **Opening things** uses app commands: `tab.new {folder}`, `tab.new {mod:"files-md", props:{folder}}`, `tab.new {folder, argv:["glow","-p","SESSION.md"]}`, `pane.focus {pane}`.

### Inside the box

```
layouts/main-work.json   clone of Herdr's main: tabs → tabs-work, panel visible, work-panel in the stack
mods/work-panel/         the panel (345 lines) — the only file you normally edit
mods/tabs-work/          clone of Herdr's tabs + one "Works" panel button (158 lines)
mods/files-md/           clone of Herdr's files: .md via TextView.markdown, props.folder (301 lines)
install/skills/          worktree-session + herdr-messaging skills installed by install.sh
install.sh               idempotent installer
RECIPE.md                the build brief Herdr asks for when sharing a layout
preview.png              the screenshot above
LICENSE / NOTICE         Apache-2.0, plus what is derived from Herdr's own mods
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `HERDR_APP_HOME` | first `/mnt/c/Users/*/.config/herdr-app` | Where mods and layouts are installed |
| `AGENTS_SKILLS` | `~/.agents/skills` | Where the workflow skills are installed |
| `CLAUDE_SKILLS` | `~/.claude/skills` | Where the skill symlinks are created |

The WSL distro is the `WSL` constant at the top of `mods/work-panel/main.js` (`"Ubuntu-22.04"` by default); change it if your distro differs.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| No `Works` tab after installing | Herdr rewrites layouts on start; the running window still uses the old one | Restart the window (`window.close`, then relaunch) |
| `Works` disappeared after `ctrl-shift-l` | The shipped `main` layout has no Works block | Switch back to `main-work` (`layout.switch`) |
| Header shows `0/0 works` | Inventory cache missing or the scan is still running (~4 min on a cold machine) | Install the `worktree-session` skill, wait for `worktree-status.sh` to fill the cache, press `r` |
| `error: 'herdr.exec': wsl.exe took longer than 30 s` | WSL cold start; the code allows 120s/180s but WSL can hang longer | Press `r`; if it persists, restart WSL (`wsl --shutdown`) |
| Disk block says `error` | `worktree-disk.py` missing (skill not installed) | Run `./install.sh` again |
| `o` opens a tab instead of typing in the filter | Focus is on the list, not the field | Click the filter or press `/`; while typing no shortcut fires |
| Panel renders blank with `could not be re-rendered` | A mod update crashed on a null child | `herdr-app status` (see `errors`), then `herdr-app check mods/work-panel` |

## Uninstall

```bash
# remove the panels
rm -rf "<herdr-app home>/mods/{work-panel,tabs-work,files-md}" \
       "<herdr-app home>/layouts/main-work.json"
# remove the skills (optional)
rm -rf ~/.agents/skills/{worktree-session,herdr-messaging} \
       ~/.claude/skills/{worktree-session,herdr-messaging}
```

Restart the window; Herdr falls back to its shipped `main` layout.

## Limitations

- **WSL-only.** The panel hardcodes `wsl.exe -d <distro>`; there is no Windows-native or macOS path.
- **Narrow dock.** The detail block stacks under the list at a fixed 400px, so long `goal` / `current` text clips.
- **Cleanup count is a weekly snapshot** from the sweep report; only the selected work gets a live verdict.
- **The clones (tabs-work, files-md, main-work) track Herdr's shipped files.** After a Herdr upgrade they can lag; blame them, not your layout, if a built-in panel starts behaving oddly.
- **Read-only by design.** No git writes, no `gc --apply`, no deletions from the panel.

## Contributing

- Issues and pull requests: <https://github.com/sudashannon/workflow/issues>
- The build brief is `RECIPE.md`; a fresh agent with an empty folder should be able to rebuild the layout from it.
- This repo carries the `herdr-layout` topic, so it is listed at <https://herdr.dev/layouts> (mods-only submissions use `herdr-mod` and appear at <https://herdr.dev/mods>).
- `mods/work-panel/main.js` is the only file that normally needs changes; the clones exist so the shipped mods stay untouched.

## Concept art

Illustrations of the idea, not screenshots — the real UI is the `preview.png` above.

<table>
<tr>
<td width="50%"><img src="docs/panel-dark.png" width="100%" alt="Dark theme concept of the panel"></td>
<td width="50%"><img src="docs/lifecycle.png" width="100%" alt="Lifecycle: start, continue, review, end"></td>
</tr>
<tr>
<td><sub>Dark-theme panel concept: cleanup group, dense rows, disk verdict.</sub></td>
<td><sub>The lifecycle the panel tracks: start → continue → review → end.</sub></td>
</tr>
</table>

## Credits & license

Apache-2.0 — see [LICENSE](LICENSE). Release notes: [CHANGELOG.md](CHANGELOG.md). `mods/tabs-work`, `mods/files-md` and `layouts/main-work.json` are modifications of components shipped with Herdr (also Apache-2.0); the exact changes are listed in [NOTICE](NOTICE). The panel itself is original work.

Built for [Herdr](https://herdr.dev) and the `worktree-session` workflow.

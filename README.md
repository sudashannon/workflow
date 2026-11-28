# Herdr Workflow

**A workspace panel for [Herdr](https://herdr.dev): every work root under `~/develop`, its state, its disk bill, and its `SESSION.md` — one click away.**

[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Herdr](https://img.shields.io/badge/herdr--app-%E2%89%A5%200.1.18-6c5ce7)](https://herdr.dev)
[![Platform](https://img.shields.io/badge/platform-WSL%20%2F%20Linux-2e7d32)](#requirements)
[![Herdr layouts](https://img.shields.io/badge/herdr.dev-layouts-ab7748)](https://herdr.dev/layouts)

[中文说明](docs/README.zh-CN.md)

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
| `d` | Re-read the disk status of the selection |
| `r` | Refresh the inventory |
| `esc` / `h` (document view) | Back to the list |
| Click a member row / `打开 work 目录` | Open a `files-md` tab rooted at that checkout / work root |

The filter matches `name`, `branch`, `state` and `kind` first; only when nothing matches does it search `goal` / `current` / `next` and label the result `· 内容匹配`.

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

## Credits & license

Apache-2.0 — see [LICENSE](LICENSE). Release notes: [CHANGELOG.md](CHANGELOG.md). `mods/tabs-work`, `mods/files-md` and `layouts/main-work.json` are modifications of components shipped with Herdr (also Apache-2.0); the exact changes are listed in [NOTICE](NOTICE). The panel itself is original work.

Built for [Herdr](https://herdr.dev) and the `worktree-session` workflow.

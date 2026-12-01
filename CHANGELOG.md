# Changelog

All notable changes to this layout are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions match git tags.

## Unreleased

Works panel UI, reworked in the card language of the concept mock.

### Changed

- Rows became cards: status dot, name, size pill, state pill, meta line, and a
  goal line behind an accent bar. The selected card carries the accent border and
  a tinted fill; groups (待清理 / 其他) get a hairline label.
- Filter field got a magnifier icon, a placeholder that names the searchable
  fields, and the panel no longer renders an empty box while loading: three
  skeleton cards stand in, and an empty result says so.
- The header keeps only `Works`, the visible/total count and the cleanup pill.
  Global health (reclaimable size, hard-link warning) moved to the footer, whose
  right side is now the health line instead of `o f d r` hints.
- The disk block shows one verdict pill (`NEEDS CLEANUP` / `ok`) instead of
  repeating the verdict word in the line below it.
- `preview.png` retaken at the same width; `mods/work-panel/search.svg` added.

### Added

- When the inventory cache is more than a day old, the panel rebuilds it once per
  process in the background (rows stay visible); the `清单已旧` chip is also the
  manual button for the same scan.
- The header reports the inventory cache's age (`清单 3m`) and flags it red as
  `清单已旧` past a day, because nothing rebuilds that cache on its own; `R`
  rebuilds it (`worktree-status.sh --json --refresh`) while the current rows stay
  visible. A cold scan takes ~4 minutes across every member checkout.
- `!` (cleanup only) and `i` (invalid only) filter modes, cleared with `esc`.
- `s` cycles the sort: recent → reclaimable size → name → state.
- `z` cycles density: auto (其他/无效 compact) → all compact → all cards; invalid
  roots are always one dim 30px row.
- `open` marker on a card whose root already hosts a pane's cwd.
- Detail: per-member dirty counts, and a `notes` / `sessions` pair that opens
  `notes/` or the newest session log.

### Fixed

- The document view read `SESSION.md` with `herdr.exec`'s 30 s default and through a
  login shell, so a cold WSL start surfaced as `wsl.exe took longer than 30 s`. It now
  reads with `cat` directly, waits 120 s like the inventory, and treats a non-zero exit
  or NUL bytes (WSL prints UTF-16 service errors, which used to render as mojibake) as
  an error with a retry hint.
- An invalid root now explains itself: the row carries its `invalid` verdict and
  the detail block shows the validator's reason (branch mismatch and friends)
  instead of hiding it in a field the panel never rendered.
- Card meta no longer prints defaults (`branch=main`, `1 wt`, `0d`, a state equal
  to its kind); the detail head no longer repeats `invalid` twice or prints `-`.
- The selected card, the reclaimable-size pill and the goal bar now agree on which
  state color they use.

## v0.1.1 — 2026-11-30

Docs only; no code changes.

### Changed

- README rewritten in the shape people expect from a popular project: badges, hero,
  feature list, quick start, usage table, data-flow diagram, repo layout,
  configuration, troubleshooting, uninstall, limitations, contributing, credits.
- New section **The workflow behind it**: root anatomy (`SESSION.md`, private log,
  `notes/`, `scripts/`, `.agent-tmp`, `work.json`, `repos/*` worktrees), the
  `/work-start → /work-continue → /work-review → /work-end` lifecycle, the approval
  and disk-budget rules, and how each panel element maps to the workflow.
- Added `install/skills/worktree-session/README.md` (human-facing skill guide) and
  linked it from both READMEs; `docs/README.zh-CN.md` mirrors the English README.
- Visuals: `docs/hero.png` (concept), `docs/panel-dark.png` (dark-theme concept),
  `docs/lifecycle.png` (lifecycle banner); `preview.png` retaken at a wider panel
  width and padded on a neutral background. Concept art is labelled as such — the
  screenshot stays authoritative.

## v0.1.0 — 2026-11-28

First public version. A Herdr layout that puts a **Works** panel in the right
dock and a **Markdown-rendering Files** panel next to it, plus the
`worktree-session` workflow skills it reads.

### Added

- `mods/work-panel` — an inventory of every work root under `~/develop`:
  - header with `N/M works`, last refresh time, `待清理` count and reclaimable size;
  - filter matching `name` / `branch` / `state` / `kind`, falling back to
    `goal` / `current` / `next` prose and labelling the result `· 内容匹配`;
  - list grouped into `待清理` and `其他`, each row `name · state · idleDays · dirty · worktrees · goal`;
  - detail block with the live disk verdict (`.agent-tmp`, `合计`, `NEEDS CLEANUP`,
    stale and root-owned counts), `打开 work 目录`, `目标` / `当前` / `下一步`, and a member table;
  - in-panel `SESSION.md` rendering through `TextView.markdown` (headings, lists,
    tables, links, inline code), scrollable and selectable;
  - keyboard: `j/k` `g/G` `enter` `o` `f` `/` `d` `r` `esc`; single click opens the
    document, double click opens a terminal in that work root (`260ms` debounce);
  - member rows and the work root open a `files-md` tree at that checkout;
  - read-only: no git writes, no `gc --apply`, no deletions.
- `mods/files-md` — clone of Herdr's Files panel that renders `md` / `markdown` / `mdx`
  with `TextView.markdown` while keeping the syntax-highlighted editor for other
  files; `props.folder` pins the tree to a folder instead of the focused terminal.
- `mods/tabs-work` — clone of Herdr's tab bar with a `Works` panel button.
- `layouts/main-work.json` — clone of Herdr's `main`: tab bar → `tabs-work`, right
  panel visible, `work-panel` in the panel stack, `header: "tabs"`.
- `install.sh` — idempotent installer: three mods + layout into the herdr-app home,
  `worktree-session` and `herdr-messaging` skills into `~/.agents/skills` (symlinked
  from `~/.claude/skills`), every replaced target backed up as `*.bak-<timestamp>`.
- `RECIPE.md`, `preview.png`, `LICENSE` (Apache-2.0), `NOTICE` (derived-file list).

### Notes

- Data comes from the `worktree-session` skill: `worktree-status.sh` (60s cache of
  `worktree-work.py list --root ~/develop`), `worktree-disk.py status`, the weekly
  `worktree-disk-sweep` report and the daily `hardlink-watch` report.
- `exec` with `wsl.exe` is given 120s/180s timeouts; the list keeps the last good
  data and says `refresh failed · 显示上次数据` instead of blanking.
- WSL only; the distro is the `WSL` constant in `mods/work-panel/main.js`.
- Herdr rewrites its shipped mods and `layouts/main.json` on every start, so the
  cloned files are the only ones that persist, and the window must restart once
  after installing.

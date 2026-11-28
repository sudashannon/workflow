# Herdr Workflow (Works panel + markdown Files)

A right-dock panel that lists every work root under `~/develop` and shows what state each one is in: how long it has been idle, how many dirty files and checkouts it has, whether its scratch space needs cleanup, and — on click — the work's `SESSION.md` rendered as a document. It also ships a Files panel variant that renders Markdown instead of showing its source.

![Herdr Workflow](preview.png)

## What you see

Top-right dock tab row, right of `Files` and `Changes`: a `Works` button (list icon). Selecting it shows one column, 300–420px wide, top to bottom:

- **Header**: `Works`, then `N/M works · <time>`, an amber `待清理 K` count when any work needs cleanup, and `可回收 <size>` from the weekly disk sweep.
- **Filter field**: one rounded input, placeholder `filter works`.
- **List**: two labelled groups — `待清理 · K` (works with reclaimable scratch, each row ending in its size) and `其他 · M`. A row reads `name · state · idleDays d · dirty * · worktrees w · goal`, the selected row filled with the theme's `selected` color.
- **Detail block** (400px, its own scroll): the selected work's `磁盘` line (`.agent-tmp <size> · 合计 <size>`, then verdict in red when it says `NEEDS CLEANUP`, plus `N stale` / `N root-owned`), `打开 work 目录`, `目标`, `当前`, `下一步`, and a `成员` list of `name  branch  dirty*`.
- **Hint bar**: `j/k 移动 · enter SESSION(md) · 点成员/目录开文件树 · o tab · f 终端 · / 过滤 · d 磁盘 · r 刷新`.

The `Files` tab in this layout is a clone that renders `.md` files (headings, bold/italic, lists, tables, links) instead of the plain-text editor.

## How it behaves

- **Click a row**: selects it, loads its disk status, and renders that work's `SESSION.md` in the same panel (document view with a `esc/h 返回` bar).
- **Double-click a row**: opens a normal terminal tab in that work's root (`tab.new {folder}`), named `sh: <work>`. Single-click is debounced 260ms so a double-click does not also open the document.
- **Document view**: `TextView.markdown`, scrollable and selectable; links open in the system browser; `esc` or `h` returns to the list; `o` opens the same file in a terminal tab through `glow -p` (pager keys: `j/k`, `/`, `q`).
- **Keys in list mode**: `j/k` or arrows move, `g/G` first/last, `enter` same as single click, `o` open in tab, `f` focus the terminal whose cwd is inside that work, `/` focus the filter, `d` re-read disk status, `r` refresh the inventory, `esc` leaves the filter.
- **Filter**: matches `name`, `branch`, `state`, `kind`; only if nothing matches does it fall back to `goal`/`current`/`next` text and the header then says `· 内容匹配`. While the field has focus every letter types and no shortcut fires.
- **Disk status**: fetched for the selected work only, cached 10 minutes per root, `d` forces a re-read; the verdict turns red on `NEEDS CLEANUP`.
- **Data refresh**: inventory re-read every 60s; the header shows `· refreshing` while a read is in flight and keeps the last good data with `refresh failed · 显示上次数据` if WSL hiccups.
- **Member rows and `打开 work 目录`**: open a `files-md` tab rooted at that checkout / work root (`props.folder`), so you can browse the working tree of any member.

## Built from

- `layouts/main-work.json` — clone of Herdr's shipped `main`. Changes: the `tabs` block's mod is `tabs-work`; the `panel` column is `hidden: false`; `panel-body` (a `stack`) has children `files` → `files-md`, `changes`, `work-panel`, with `active: "work-panel"` and `header: "tabs"`.
- `mods/tabs-work/` — clone of shipped `mods/tabs`; the only addition is `.child(panelButton("work-panel", "Works", "mods/work-panel/work.svg"))` after the `changes` button. `panelButton` already does `layout.select {stack:"panel-body", child:id}` + `layout.show {id:"panel"}`.
- `mods/work-panel/` (original, ~345 lines) — `View` from `gpui-kit`, `v_flex/h_flex/Input/InputState/TextView` from `gpui-base`, `exec/panes/run/theme` from `herdr`.
  - Inventory: `exec("wsl.exe", ["-d","Ubuntu-22.04","-e","bash","-lc", ...], {timeout:120000})` cats `~/.cache/omp-worktree-session/list-*.json` between `@@WORKS`/`@@SWEEP`/`@@HARDLINK` markers, then `JSON.parse` of the first section; the sweep section is parsed for `合计可回收：**X**` and per-root `| \`root\` | 6.0G |` rows.
  - Disk: `worktree-disk.py status <root> --max-gb 5`, parsed for `.agent-tmp total`, `total for this root`, `verdict`, `STALE` count, `root-owned` count.
  - Document: `SESSION.md` read with `cat`, rendered by `TextView.markdown(id, text).scrollable(true).selectable(true)`.
  - Commands used: `tab.new {folder}`, `tab.new {mod:"files-md", props:{folder}}`, `tab.new {folder, argv:["glow","-p","SESSION.md"]}`, `pane.focus {pane}`.
- `mods/files-md/` — clone of shipped `mods/files`; additions: `TextView` import from `gpui-base`, `show()` stores Markdown bodies (`md`/`markdown`/`mdx`) in `this.mdText` instead of an `EditorState`, `render()` draws a `TextView.markdown` for them, and `props.folder` (`fixedRoot` + `ctxKey()`/`refresh()`/`current()`) pins the tree to a folder instead of the focused terminal's cwd.
- `install.sh` — idempotent installer; copies the three mods and the layout into the herdr-app home (found via `/mnt/c/Users/*/.config/herdr-app`, override with `HERDR_APP_HOME`), backs up every target, then installs the two skills from `install/skills/` into `~/.agents/skills/` and links them under `~/.claude/skills/`.

## Watch out

- **Herdr rewrites its shipped `mods/files`, `mods/tabs` and `layouts/main.json` on every start.** All edits live in the clones; the layout only takes effect after the window restarts, and `layout.switch main` silently drops the Works tab.
- **WSL-only as shipped.** The mod shells out to `wsl.exe -d Ubuntu-22.04`; the distro name is the `WSL` constant at the top of `mods/work-panel/main.js`. There is no native Windows or macOS path.
- **Needs the `worktree-session` skill** (installed by `install.sh`) for the inventory cache; without `worktree-disk.py` the disk block shows an error and the list may be empty on a cold machine (the cache scan takes ~4 minutes).
- **Never spawn from inside a spawn.** `refresh()` awaits `fetchDisk()` inline; calling `cx.spawn` inside it hung the view with `loading…` and an empty list.
- **`exec` defaults to a 30s timeout**, which WSL sometimes exceeds on a cold start — the code passes 120s/180s and keeps the previous rows on failure.
- **`TextView` comes from `gpui-base`**, not `gpui-kit`; importing it from `gpui-kit` fails the mod load with `Could not find export 'TextView'`.
- **Panel is narrow.** Detail is stacked under the list at a fixed 400px; long `goal`/`current` text clips rather than wrapping to a nicer height.
- **`待清理 K` is a weekly snapshot** from `worktree-disk-sweep/latest.md`, not live; the live verdict only appears for the selected work.
- Read-only: the panel never runs a git write, `gc --apply`, or deletes anything.

## Done when

- `herdr-app check mods/work-panel`, `... mods/tabs-work`, `... mods/files-md` all pass, and `herdr-app status` reports `layout: main-work` with `errors: []`.
- The top-right row shows `Files`, `Changes`, `Works`; clicking `Works` shows `N/N works` with a timestamp (not `0/0`).
- Clicking a row renders that work's `SESSION.md` (headings, lists, inline code); `esc` returns to the list.
- Double-clicking a row opens a terminal tab whose prompt is in that work root.
- Typing `kmc` in the filter narrows the list and shows `· 内容匹配` only when the match came from prose; typing `o` in the field types a letter instead of opening a tab.
- Selecting a work shows `磁盘 .agent-tmp … · 合计 …` and either `verdict: ok` or `NEEDS CLEANUP`.
- Clicking a member row opens a `files-md` tab titled `files: <member>` listing that checkout.

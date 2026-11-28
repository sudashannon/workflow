# herdr-workflow

Herdr App 的 **Works 面板**插件，加上 `worktree-session` 工作流技能的一体化安装仓库。

面板在 Herdr 右上角与 `Files`、`Changes` 同一排，列出 `~/develop` 下的全部 work 根：状态、待清理分组、实时磁盘判定、SESSION.md 渲染、成员目录跳转。

## 安装

在 **WSL** 里执行（安装脚本要用 `cmd.exe`/`wslpath` 找 Windows 侧的 Herdr 配置目录）：

```bash
./install.sh
```

安装内容（幂等，覆盖前一律先备份为 `*.bak-<时间戳>`）：

| 目标 | 内容 |
|---|---|
| `<herdr-app>/mods/work-panel` | 面板本体 |
| `<herdr-app>/mods/tabs-work` | 自带 `tabs` 的克隆，多一个 `Works` 按钮 |
| `<herdr-app>/mods/files-md` | 自带 `files` 的克隆：`.md` 用 `TextView.markdown` 渲染，支持 `props.folder` |
| `<herdr-app>/layouts/main-work.json` | 自带 `main` 布局的克隆，挂上 Works 面板 |
| `~/.agents/skills/worktree-session` | 工作流技能（work 根、worktree、磁盘治理） |
| `~/.agents/skills/herdr-messaging` | `hc` 跨会话通信技能 |
| `~/.claude/skills/*` | 上面两个技能的软链，给 Claude Code 用 |

`HERDR_APP_HOME` 可覆盖配置目录；`AGENTS_SKILLS` / `CLAUDE_SKILLS` 可覆盖技能目录。

**安装后需要重启 herdr-app 窗口**：Herdr 每次启动都会用自己的 `mods/files`、`mods/tabs`、`layouts/main.json` 覆盖同名文件，所以只有重启后才会重新读 `main-work` 布局。终端在 herdr-core 里，重启窗口不影响它们。

重启后：右上角出现 `Works`；命令面板（`Ctrl+P`）里也有 "Work 面板" 可当浮层打开。

## 使用

| 操作 | 行为 |
|---|---|
| 列表 `j/k`、`g/G` | 移动选择 |
| 单击行 | 在面板内渲染该 work 的 `SESSION.md`（`TextView.markdown`） |
| 双击行 | 在 work 根开一个普通终端 tab |
| `enter` | 同单击 |
| `o` | 在 tab 里用 `glow` 打开 SESSION.md（终端 pager） |
| `f` | 跳到 cwd 属于该 work 的终端 |
| `/` | 聚焦过滤框（输入时不再触发快捷键，`Esc` 退出） |
| `d` | 重取该 work 的磁盘状态 |
| `r` | 刷新清单 |
| `esc` / `h` | 从文档视图返回 |
| 点成员行 | 在新 tab 打开该 checkout 的 `files-md` 文件树 |
| 点 `打开 work 目录` | 同上，目标是 work 根 |

数据来源：`worktree-session` 技能的 `worktree-work.py list --root ~/develop`（经 `worktree-status.sh` 的 60s 缓存），磁盘判定来自 `worktree-disk.py status`，健康徽标来自 `worktree-disk-sweep` 周报与 `hardlink-watch`。

## 仓库结构

```
mods/work-panel/            面板本体（main.js 是唯一要维护的源码）
mods/tabs-work/             克隆：自带 tabs + Works 按钮
mods/files-md/              克隆：自带 files + markdown 渲染 + props.folder
layouts/main-work.json      克隆：自带 main 布局，挂上 Works 面板
install/skills/worktree-session/   SKILL.md + references/ + scripts/ + templates/
install/skills/herdr-messaging/    SKILL.md
install.sh
RECIPE.md                   投稿/NPC 用的构建说明书
preview.png                 面板截图
LICENSE / NOTICE            Apache-2.0 与衍生来源声明
```

`gpui-kit.d.ts`（779K）和 `jsconfig.json` 是 `mod.clone` 带来的编辑器提示文件，故意不纳入仓库；需要时运行 `herdr-app check <mod 目录>` 或重新 `mod.clone` 即可。

## 已知限制

- 布局是 `main-work` 克隆；`layout.switch main` 会失去 Works 按钮与 md 渲染的 Files。
- `待清理 N` 分组来自每周 sweep 报告（静态），实时判定看选中项的磁盘块。
- 面板宽度受限时详情改为上下堆叠；行内 goal 会截断。
- 双击与单击共用去抖（260ms），快速连点两次会命中双击。

## 发布到 Herdr 社区

Herdr 用 GitHub topic 自动收录（无发布 CLI）：

- 本仓库（layout 形态）加 topic **`herdr-layout`**，约一小时内出现在 <https://herdr.dev/layouts>。
- 只收录一个 mod 时加 `herdr-mod`，出现在 <https://herdr.dev/mods>。

`mods/tabs-work`、`mods/files-md`、`layouts/main-work.json` 衍生自 Herdr 自带文件（Apache-2.0），来源与改动写在 `NOTICE`。

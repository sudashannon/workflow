# Herdr Workflow（中文说明）

给 [Herdr](https://herdr.dev) 加一个 **Works 面板**：把你 `~/develop` 下所有 work 根的状态、磁盘账单和 `SESSION.md` 放在一个面板里，一键可读。

英文主文档见 [../README.md](../README.md)。

<img src="../preview.png" width="430" alt="Works 面板">

## 它解决什么

Herdr 有 spaces/tabs/panes，但没有"我有哪些 work、哪个该清理、上次做到哪"的视图。这个布局在右上角 `Files` / `Changes` 旁加一个 **Works** 标签，并把 `Files` 换成会**渲染 Markdown** 的版本。

它是为 `worktree-session` 工作流（`~/develop/<id>/` + `SESSION.md` + `notes/` + `repos/`）设计的，技能本身也在这个仓库里，一次安装到位。

## 功能

- 列出全部 work 根：状态、闲置天数、脏文件数、checkout 数、目标；60 秒刷新（带缓存）。
- **待清理分组**：有可回收 scratch 的 work 排在最上面并标出大小；选中项显示实时磁盘判定（`.agent-tmp`、合计、`NEEDS CLEANUP`、stale / root-owned 计数）。
- **面板内渲染 `SESSION.md`**：标题、列表、表格、链接、行内代码，不再跳 tab、不进 pager。
- **需要时跳出去**：双击行开终端（该 work 根）；点成员/目录用 Files 打开对应 checkout；`o` 用 `glow` 在 tab 里打开。
- 键盘优先：`j/k`、`g/G`、`enter`、`o`、`f`、`/`、`d`、`r`、`esc`；过滤框输入时不会误触快捷键。
- 只读：不做任何 git 写、不执行 `gc --apply`、不删文件。

## 安装

环境要求：Windows 上的 `herdr-app ≥ 0.1.18`，终端由 `herdr-core`（WSL）承载；WSL 里需要 `git`、`python3`、`glow`（仅 `o` 用）。

```bash
git clone https://github.com/sudashannon/workflow.git ~/develop/herdr-workflow
cd ~/develop/herdr-workflow
./install.sh
```

`install.sh` 幂等，覆盖前会备份为 `*.bak-<时间戳>`，做三件事：

1. 三个 mod → `<herdr-app 配置目录>/mods/`；
2. `layouts/main-work.json` → `<herdr-app 配置目录>/layouts/`；
3. `install/skills/` 下的两个技能 → `~/.agents/skills/`，并软链到 `~/.claude/skills/`（给 Claude Code）。

然后**重启窗口**让 Herdr 重新读取布局（终端在 herdr-core 里，不受影响）：

```bash
herdr-app do window.close
herdr-app
```

右上角就会出现 `Files`、`Changes`、`Works`。命令面板（`Ctrl+P`）里也能搜到「Work 面板」以浮层打开。

## 用法

| 操作 | 行为 |
|---|---|
| `j/k`、`↑/↓` | 移动选择 |
| `g/G` | 首个 / 最后一个 |
| 单击行、`enter` | 选中并在面板内渲染该 work 的 `SESSION.md` |
| 双击行 | 在该 work 根开终端 tab |
| `o` | 在 tab 里用 `glow -p` 打开同一份文档 |
| `f` | 跳到 cwd 属于该 work 的终端 |
| `/` | 聚焦过滤框（输入时无快捷键；`esc` 退出） |
| `d` | 重新读取该 work 的磁盘状态 |
| `r` | 刷新清单 |
| `esc` / `h` | 从文档视图返回列表 |
| 点成员行 / `打开 work 目录` | 新 tab 用 Files 打开该 checkout |

过滤先匹配 `name / branch / state / kind`；都没命中才搜索 `goal / current / next`，并在标题标 `· 内容匹配`。

## 目录结构

```
layouts/main-work.json   自带 main 的克隆：tabs → tabs-work、右侧 panel 可见、stack 里加 work-panel
mods/work-panel/         面板本体（345 行，通常只需要改这里）
mods/tabs-work/          自带 tabs 的克隆 + 一个 Works 按钮（158 行）
mods/files-md/           自带 files 的克隆：.md 用 TextView.markdown 渲染，支持 props.folder（301 行）
install/skills/          worktree-session + herdr-messaging
install.sh               幂等安装脚本
RECIPE.md                社区要求的构建说明书
preview.png              截图
LICENSE / NOTICE         Apache-2.0 与衍生来源说明
```

## 配置

| 变量 | 默认 | 用途 |
|---|---|---|
| `HERDR_APP_HOME` | 首个 `/mnt/c/Users/*/.config/herdr-app` | 安装目标 |
| `AGENTS_SKILLS` | `~/.agents/skills` | 技能安装目录 |
| `CLAUDE_SKILLS` | `~/.claude/skills` | 技能软链目录 |

WSL 发行版名字在 `mods/work-panel/main.js` 顶部的 `WSL` 常量（默认 `Ubuntu-22.04`）。

## 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| 装完没有 `Works` | Herdr 启动时会重写自带布局，当前窗口还用旧的 | 重启窗口 |
| `ctrl-shift-l` 之后 Works 没了 | 切到了自带的 `main` | 切回 `main-work` |
| 标题显示 `0/0 works` | 清单缓存还没生成（冷机扫描约 4 分钟） | 等缓存生成后按 `r` |
| `wsl.exe took longer than 30 s` | WSL 冷启动 | 按 `r`；持续则 `wsl --shutdown` |
| 磁盘块显示 error | 技能没装（缺 `worktree-disk.py`） | 重跑 `./install.sh` |
| 过滤框里打 `o` 却开了 tab | 焦点在列表而非输入框 | 点输入框或用 `/` |

## 卸载

```bash
rm -rf "<herdr-app home>/mods/{work-panel,tabs-work,files-md}" \
       "<herdr-app home>/layouts/main-work.json"
rm -rf ~/.agents/skills/{worktree-session,herdr-messaging} \
       ~/.claude/skills/{worktree-session,herdr-messaging}
```

重启窗口即回到自带 `main` 布局。

## 已知限制

- 仅 WSL：面板写死 `wsl.exe -d <distro>`。
- 右侧 dock 较窄，详情在列表下方固定 400px，长文本会截断。
- 待清理数量来自每周 sweep 快照；只有选中项是实时判定。
- 三个克隆跟随 Herdr 自带文件，升级后可能落后于官方版本。
- 只读设计，不做清理动作。

## 许可

Apache-2.0（见 [LICENSE](../LICENSE)）。`mods/tabs-work`、`mods/files-md`、`layouts/main-work.json` 改自 Herdr 自带文件，改动点写在 [NOTICE](../NOTICE)。

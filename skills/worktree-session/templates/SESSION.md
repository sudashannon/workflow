# SESSION — <work-id>（L0 索引）

<!-- 工作根不是 Git 仓库；跨仓命令必须使用 git -C <root>/repos/<name>。成员权威清单见 work.json。 -->

## 定位

- **状态**: `active` <!-- active | paused | delivered | merged | archived | abandoned -->
- **最近更新**: <YYYY-MM-DD HH:MM>
- **工作根**: <absolute path>
- **目标**: <一句话>
- 当前: <当前阶段 / 下一步动作>
- **未决**: <待确认问题 / 无>
- **阻塞**: <阻塞原因 / 无>

## 目标与进度

- 验收标准: <可观察条件>
- 非目标: <不做什么>
- 关键决策: <摘要 + 指针>
- 整体验证: <跨成员验证命令与结果；未完成则明确写明>

## 待执行任务（/work-start 只记录；用户 /move 后由 /work-continue 逐项建 todo）

- [ ] <逐项保留用户明确列出的任务与验收要求；没有则写“无”>

## 主题页索引（notes/）

| 主题页 | 摘要 |
| --- | --- |
| `notes/<主题>.md` | <一行摘要> |

## 日志索引（每个 session 独立）

| 日志 | 主题 | 状态 |
| --- | --- | --- |
| `SESSION-<session-id>.md` | <工作内容> | <进行中 / 已交接 / 已完成> |

## 遗留状态

- 未提交改动: <逐成员列出 / 无>
- 运行中: <服务 / 无>
- 临时占用: `scratch/` <大小 / 无>，`retained/` <内容 / 无>，磁盘自检 <ok / NEEDS CLEANUP 及处理>
- 接手者下一步: <具体动作>

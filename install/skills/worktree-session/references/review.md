# /work-review — 全成员只读审查

**只读**：不写 Git、manifest、SESSION、Stele claim/wiki/todo，不清理。参数唯一匹配 root/member/name/branch/path；多命中列候选并询问。新工作根用 `scripts/worktree-work.py list --root <root>` 取得候选，随后必须对 Git 根运行 `verify <root>`；Gitless 根校验 root SESSION 与 manifest（可缺省或恰为 `{"version":1,"members":[]}`），不运行 Git 命令。其 Entry 的 `paths` 首项可能是非 Git root，其余为成员路径，`.root` 标 coordinator，`.members` 是逐 Git 成员事实；Gitless 显示 branch/dirty `-`（不适用）、wts `0`。不得把 root 当 Git 仓库，不运行 `omp worktree list` 扫描根成员。旧平铺布局继续通过 `worktree-status.sh --json/--sessions` 审查。畸形非空 manifest 必须作为 invalid entry 保留，阻止清理。

对 Git 根逐成员检查：manifest 和路径约束、top-level/common-dir/branch、一致的 base/baseSha、HEAD 与 dirty 明细、对应 MR 的权威实时终态；不可由 ancestry 宣称 MR merged。Gitless 根按 SESSION 可观察验收标准审查；其生命周期、Stele claim/wiki/todo、状态及归档规则相同，只跳过 Git/MR/dirty/member removal 步骤。核对根 `SESSION.md` 的总体状态、日志/notes 索引、整体验收及所需验证，查看每个成员是否有独立 SESSION（不应有总体状态副本）。未完成验收/验证、MR/CI/讨论或 dirty 未核清时不得建议清理。

输出每成员证据和结论，明确未检查项。仅建议后续 `/work-end`；删除和任何 Git 写操作均需逐仓、逐操作明确批准。**绝不调用 `omp worktree clear`。**
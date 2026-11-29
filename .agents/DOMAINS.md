# DOMAINS.md — 责任域表

> 人工维护，agent 只读。域边界以路径前缀匹配，最长前缀优先。
> agent 发现缺域时在任务文件 `## 建议` 中提出，不得自行扩权。

| 域 ID | 路径前缀 | 允许的改动类型 | 建议验证命令 | 说明 |
|---|---|---|---|---|
| `meta` | `.agents/` | 任务/锁/决策记录 | — | agent 可写 tasks/locks/approvals/decisions/handoff，**本文件只读** |
| `prompts` | `Cleaning/prompts/` | 提示词、CHANGELOG | 离线复检最近批次（不调 API） | 改动属高风险 H2，须同步 CHANGELOG |
| `rules` | `Cleaning/rules/` | alias_map、blocklist | 规则加载 + 离线重放最近批次 | 改动属高风险 H3，须同步 review_log |
| `scripts` | `Cleaning/scripts/` | Python 脚本 | `python -m py_compile <文件>` + 离线管线模拟 | 禁止在验证时调 API |
| `eval` | `Cleaning/eval/` | gold、results 快照 | JSON 合法性校验 + 技能总数统计 | gold-30 只追加，属高风险 H4 |
| `out` | `Cleaning/out/` | **只增不删不覆写** | 文件存在性 + 行数核对 | 删批次属高风险 H6 |
| `docs` | `docs/`、`README.md`、各目录 `README.md` | 纯文档 | — | |
| `archive` | `归档/`、`FineTuning/`、`config/`、`test/` | 文档与归档物 | — | FineTuning 已清空产物，只保留结构 |
| `data` | `Origin data/` | **只读，禁止一切写操作** | — | 原始数据 11 万+ 条，不可再生 |

## 待填/待确认

- [ ] `负责人` 列暂缺（单人项目暂不需要，多人协作前补齐）
- [ ] `test/` 与 `test.zip` 的归属与去留（当前归 `archive`）
- [ ] 根目录 `config.yaml`（若存在）与 `Cleaning/config.yaml` 的域归属确认

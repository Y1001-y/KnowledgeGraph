# 知识图谱项目仓库

从招聘 JD 抽取技能 → 归一化 → 本地分类 → 频次统计，产出技能层数据底座。

> 🚀 **怎么启动**：见 [`启动说明.md`](启动说明.md)（Docker 口径，日常运行不再依赖 WSL）。

## 目录

| 目录 | 职责 |
| ---- | ---- |
| `Cleaning/` | **云端清洗管线**：Qwen3-14B 抽取 + 别名归一 + 黑名单过滤；prompt / 规则 / 评估在各自子目录 |
| `FineTuning/` | **本地分类 + 统计**：roberta 三分类训练、词表标注、频次统计；入口 `Scripts/run_pipeline.py` |
| `Origin data/` | 原始 CSV（BOSS 直聘导出），不入库 |
| `docs/` | 架构与实现文档（含清洗管线全链路说明） |
| `config/` | 暂存配置文件 |
| `归档/` | 历史方案（数据预处理、微调）与技术选型分析，保留不删 |
| `.agents/` | 多 agent 协作的责任域 / 任务 / 决策留痕；规范见 `AGENTS.md` |

## 当前状态（2026-12-01）

- 云端清洗已完成 2000 条（014 训练集 + 017 测试集，017 为 v9 prompt 重跑），支持 `--offset` 分段
- 本地三分类已训练（硬技能/软技能/剔除，macro-F1 0.7732），剔除类是短板
- 统计入口：`FineTuning/Scripts/classify_and_stats.py`（吃清洗 JSON，出三 sheet Excel），Docker 一条 `docker run` 命令即可
- **本地运行环境已改为 Docker**（根目录 `Dockerfile`，镜像 `kg-cls`），不再依赖 WSL；完整流程见 [`启动说明.md`](启动说明.md)
- 已知问题与口径备忘见 `AGENTS.md` §15；架构细节见 `docs/清洗管线-架构与实现.md`

> ⚠️ `Cleaning/scripts/run_extract.py` 内有明文 API Key 且已推 GitHub，须尽快改环境变量并轮换密钥。


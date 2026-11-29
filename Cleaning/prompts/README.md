# prompts/ — 抽取提示词

| 文件 | 说明 |
|---|---|
| `extract_skills.md` | **当前生效的 prompt**。整个文件就是 system prompt，无任何元信息 |
| `CHANGELOG.md` | 版本演进记录（v1→v6），每版含结构、改动点、实测指标 |

## 修改规矩

1. 改前先看 CHANGELOG 最后一版，避免重复或冲突的改动
2. 一次只改一处，改完用 `eval/jd-sample-10.txt` 的 dev 集（第 1–5 条）验证
3. 改完必须在 CHANGELOG 加一行：版本号、日期、改了什么、为什么
4. 示例只能取自 dev 集，不得取自 test 集（第 6–10 条）
5. 剩余噪声交给 `../rules/blocklist.yaml`，不要无限制往 prompt 里堆禁止条目

## 运行条件（2026-11-09）

| 项 | 当前值 | 说明 |
|---|---|---|
| 抽取模型 | `Qwen/Qwen3-14B` | 由 `../scripts/run_extract.py` 顶部 `MODEL` 控制，不在本目录配置 |
| 单次条数 | 50 | 同上，命令行 `--n` 可临时覆盖 |
| 采样参数 | `temperature=0`、`top_p=1`、`max_tokens=512`、思考模式关闭 | 抽取任务必须确定性输出 |

提示词与模型版本相互独立：`extract_skills.md` 不包含任何模型型号信息，更换模型时本文件无需改动，
但**历史实测指标不可跨模型比较**，换模型后须在 `../eval/gold/gold-30.jsonl` 上重新建立基线。
本次变更（8B → 14B、30 → 50 条）的记录见 `CHANGELOG.md` 文末。

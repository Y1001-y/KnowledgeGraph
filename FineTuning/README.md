# FineTuning

> **2026-11 当前状态：本地三分类 + 频次统计已落地；生成式微调（8B/14B）路线已废弃。**  
> 架构分工：**云端只做清洗**（`../Cleaning/`，Qwen3-14B 抽技能 + alias/blocklist 后处理），  
> **本地做分类 + 统计**（roberta 三分类，离线推理，零 API 费用）。  
> 生成式 SFT 蒸馏（`train_sft.py`、`*_蒸馏14B.jsonl`）曾于 11-17 尝试，11-18 确认方向错误  
> （那是教模型做抽取，不是分类）已停止，脚本与数据保留备用但不在主链路上。  
> 旧路线结论见 [`归档/ModelFineTuning/`](../归档/ModelFineTuning/README.md) 第二节。

## 一、当前数据链路

```
Origin data/*.csv（BOSS 直聘导出）
  │
  ├─ ① 云端清洗      ../Cleaning/scripts/run_extract.py（Qwen3-14B）
  │                  抽取 + NFKC/别名归一 + 黑名单过滤
  │                  产物：../Cleaning/out/NNN-*-result.jsonl
  │
  ├─ ② 词表与标注    build_terms.py（去重 → 7639 唯一词）
  │                  label_terms.py（云端一次性打标，非主链路）
  │                  + 标注修正.json（40 项人工修正）
  │
  ├─ ③ 本地分类      train_classifier.py（hfl/chinese-roberta-wwm-ext，102M）
  │                  三分类：硬技能 / 软技能 / 剔除
  │                  模型：Outputs/roberta-cls-skills/（macro-F1 0.7732）
  │
  └─ ④ 统计导出      classify_and_stats.py（吃 result.jsonl，唯一词推理）
                     硬/软频次各取前 50% → 技能分类统计.xlsx（3 sheet）
```

### 运行环境：Docker（当前口径）

本地分类与统计跑在 Docker 容器里（根目录 `Dockerfile`，镜像 `kg-cls`），**不再依赖 WSL / venv**。

```bash
# 首次构建镜像（一次即可）
docker build -t kg-cls .

# 日常对某批清洗结果分类统计（挂载项目目录，输出到宿主机）
docker run --rm -v d:/study/KnowledgeGraph:/workspace kg-cls \
  python3 FineTuning/Scripts/classify_and_stats.py \
  --results Cleaning/out/017-Qwen3-14B-1000-result.jsonl \
  --model   FineTuning/Outputs/roberta-cls-skills \
  --out     FineTuning/Outputs/技能分类统计_017.xlsx
```

- 挂载路径用 Windows 盘符格式 `d:/study/KnowledgeGraph`（`/d/`、`/mnt/d/` 均无效，已实测）。
- 容器内工作目录是 `/workspace`，路径一律相对它写，不要再用 `../Outputs` 这种 WSL 相对路径。
- GPU 训练（可选）仍可在 WSL 里跑，容器默认 CPU 推理；两者不是互斥关系。

**启动入口统一见仓库根目录 [`启动说明.md`](../启动说明.md)**（Docker 口径，不再依赖 WSL）。  
日常出报表：上面的 `docker run` 命令（直接用已训模型，约 30 秒）。  
重训（可选，仅 WSL venv 有训练环境）：`python3 run_pipeline.py`（脚本内置 venv 自动切换，无需 source）。  
架构细节见 [`docs/清洗管线-架构与实现.md`](../docs/清洗管线-架构与实现.md) §8。

## 二、目录说明

| 目录                                 | 当前内容                                                | 说明                                    |
| ---------------------------------- | --------------------------------------------------- | ------------------------------------- |
| `Datasets/Raw/`                    | 空（`.gitkeep`）                                       | 原始数据放 `../../Origin data/`，这里不入库      |
| `Datasets/Processed/分类器/`       | 词表 7639 / 标注结果 / 标注修正.json / `train_cls.jsonl`（6875）+ `test_cls.jsonl`（764） | **主链路**。三分类器的训练与测试数据              |
| `Datasets/Processed/{训练集,测试集}/` | 旧词典口径 8982/498 + `*_蒸馏14B.jsonl`（各 1000）         | **备用**。SFT 蒸馏路线已废弃，数据保留不删            |
| `Datasets/Samples/`                | 空（`.gitkeep`）                                       | 10 条样本已迁至 [`../Cleaning/eval/jd-sample-10.txt`](../Cleaning/eval/jd-sample-10.txt) |
| `Scripts/`                         | 分类链：`build_terms.py`、`label_terms.py`、`build_cls_dataset.py`、`train_classifier.py`、`inspect_errors.py`、`classify_and_stats.py`、`run_pipeline.py`；备用：`build_sft_distill.py`、`train_sft.py`、`prepare_dataset.py`、`audit_data.py`、`infer_csv.py`、`export_terms_csv.py` | **保留**，见下节用途 |
| `Outputs/roberta-cls-skills/`      | 三分类模型（391M）+ `eval_report.txt`                    | **主链路**。本地分类器，离线推理                   |
| `Outputs/*.csv`                    | 技能分类统计 / 词表三类清单 / 分类器错误样本              | 统计产出，可随时由脚本重生成                      |
| `Outputs/eval/`、`Outputs/predict/` | 空（`.gitkeep`）                                       | 微调时代的评估/预测目录，已清空                   |
| `Docs/`                            | `训练记录.md`                                           | 历史踩坑笔记，其中 Qwen3 思考模式等条目对云端调用仍然适用      |
| `Notebooks/`                       | 空（`.gitkeep`）                                       | —                                     |
| `config/`                          | 空                                                   | 超参 yaml 属微调时代产物，已随训练脚本移除              |

## 三、脚本清单

### 主链路（分类 + 统计）

| 脚本 | 用途 |
| ---- | ---- |
| `run_pipeline.py` | 训练入口（可选，仅 WSL venv 有训练依赖）：训练→错误分析→统计；自动切 venv；日常分类统计走 Docker，见 `启动说明.md` |
| `build_terms.py` | 清洗结果 → 去重词表（7639 词 + 出现岗位数） |
| `label_terms.py` | 云端 Qwen3-14B 一次性打标（带断点续跑、连接重置重试） |
| `build_cls_dataset.py` | 标注结果 + 修正 → 分层 90/10 切分 train/test_cls.jsonl |
| `train_classifier.py` | roberta 三分类训练，`--oversample-drop N` 缓解剔除类失衡 |
| `inspect_errors.py` | 错误样本分析（混淆方向 + 按岗位数排序的 CSV） |
| `classify_and_stats.py` | 吃 result.jsonl → 本地分类 → 频次 Excel（硬/软各前 50%） |
| `export_terms_csv.py` | 词表三类全量清单导出 CSV（底稿视图） |

### 备用（SFT 蒸馏路线，已废弃未删）

| 脚本 | 原用途 | 现状 |
| ---- | ---- | ---- |
| `build_sft_distill.py` / `train_sft.py` | 清洗结果 → Alpaca SFT → QLoRA 训练 | 8B 训练曾方向错误（做抽取不是分类），保留备用 |
| `prepare_dataset.py` | 正则词典抽技能 → SFT jsonl | 只用词典部分（209 条规范名 + 别名） |
| `audit_data.py` | 数据体检 8 维度 | 原样可用，清洗前后各跑一次 |
| `infer_csv.py` | 调本地微调模型批量推理 | 骨架可参考，推理后端已换成云端 API |

## 四、已移除的内容

| 移除项                                                                                            | 体积   | 时间         |
| ---------------------------------------------------------------------------------------------- | ---- | ---------- |
| `Outputs/qwen3-8b-skills-lora/`（LoRA adapter ×3 + optimizer.pt ×2 + tokenizer / trainer_state） | 454M | 2026-11-02 |
| `Scripts/unsloth_compiled_cache/`                                                              | 2.6M | 2026-11-02 |
| `Scripts/train_sft.py`、`eval_sft.py`、`test_load.py`、`download_model.sh`                        | —    | 2026-11-02 |
| `Outputs/eval/`（summary.json、技能级报表.xlsx、样本级明细.xlsx）                                            | 53K  | 2026-11-02 |
| `Outputs/predict/`（两轮预测结果 csv / xlsx）                                                          | 36K  | 2026-11-02 |

整个目录从 541M 降到 85M，剩下的 85M 全是数据集。

## 五、下一步

> 清洗链路的资产已独立到 [`../Cleaning/`](../Cleaning/)。

1. **改善剔除类召回**（当前 F1 0.573 是短板）：`python3 run_pipeline.py --inspect --epochs 4 --oversample-drop 2`，
   看剔除类 F1 是否回到 0.65+；不行再考虑 class weight 或 large 底座
2. **统计正式产出**：装 openpyxl 后 `python3 run_pipeline.py --skip-train` 出 Excel（当前降级 CSV）
3. **扩数据**：新清洗批次攒够后并入词表重新标注，扩充训练集；测试集保持不动做回归基准
4. **全量跑批**：先补断点续跑（`jsonl` 目前覆盖写），再上 11,468 条

详见 [`docs/清洗管线-架构与实现.md`](../docs/清洗管线-架构与实现.md) §8。

详见 [`归档/ModelFineTuning/README.md`](../归档/ModelFineTuning/README.md) 第二节「停止的技术原因」，  
那里有输出上界锁死的机理推导与吞吐实测数据。

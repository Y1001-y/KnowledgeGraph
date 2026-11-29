#!/usr/bin/env bash
# 分类器错误样本分析（诊断剔除类 F1 偏低）
cd /mnt/d/study/KnowledgeGraph/FineTuning/Scripts || exit 1
PY=/home/yy/unsloth-work/.venv/bin/python
"$PY" inspect_errors.py --model "../Outputs/roberta-cls-skills" --test "../Datasets/Processed/分类器/test_cls.jsonl"
echo
echo "===== 完成，按回车关闭窗口 ====="
read

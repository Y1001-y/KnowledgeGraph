#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
inspect_errors.py — 分类器错误样本分析（诊断剔除类 F1 偏低的原因）

用法（WSL）:
  cd /mnt/d/study/KnowledgeGraph/FineTuning/Scripts
  python inspect_errors.py \
      --model "../Outputs/roberta-cls-skills" \
      --test  "../Datasets/Processed/分类器/test_cls.jsonl"

输出:
  · 终端：混淆矩阵摘要 + 每对混淆方向的数量
  · ../Outputs/分类器错误样本.csv：全部错分词（term / 真实 / 预测 / 岗位数，
    按岗位数降序——高频错分词优先补进 标注修正.json）
"""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

LABELS = ["硬技能", "软技能", "剔除"]


def main():
    ap = argparse.ArgumentParser(description="分类器错误样本分析")
    ap.add_argument("--model", required=True)
    ap.add_argument("--test", required=True)
    args = ap.parse_args()

    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(args.model)
    model = AutoModelForSequenceClassification.from_pretrained(args.model)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device).eval()

    rows = []
    for line in Path(args.test).read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            rows.append((d["text"], int(d["label"]), d.get("count", 0)))
    print(f"测试集 {len(rows)} 条")

    preds = []
    bs = 256
    with torch.no_grad():
        for i in range(0, len(rows), bs):
            enc = tok([r[0] for r in rows[i:i + bs]], truncation=True, max_length=32,
                      padding=True, return_tensors="pt").to(device)
            preds += model(**enc).logits.argmax(-1).tolist()

    # 混淆摘要
    conf = Counter()
    for (t, y, c), p in zip(rows, preds):
        if y != p:
            conf[(LABELS[y], LABELS[p])] += 1
    print("\n混淆方向（真实 → 预测，错分数量）：")
    for (a, b), n in conf.most_common():
        print(f"  {a} → {b}: {n}")
    n_err = sum(conf.values())
    print(f"\n错分总数 {n_err}/{len(rows)}（{n_err / len(rows):.1%}）")

    # 错误样本明细（高频在前）
    out = Path(args.model).parent / "分类器错误样本.csv"
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["技能词", "真实", "预测", "出现岗位数"])
        errs = [(t, LABELS[y], LABELS[p], c) for (t, y, c), p in zip(rows, preds) if y != p]
        errs.sort(key=lambda x: -x[3])
        for row in errs:
            w.writerow(row)
    print(f"错误样本已导出（按岗位数降序，优先补人工修正）：{out}")


if __name__ == "__main__":
    main()

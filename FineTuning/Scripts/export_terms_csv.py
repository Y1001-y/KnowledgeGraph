#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""导出三类词表清单 CSV（免 openpyxl 依赖）"""
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(r"D:\study\KnowledgeGraph")
cls_dir = ROOT / "FineTuning/Datasets/Processed/分类器"
labels, counts = {}, {}
for line in (cls_dir / "词表_2000批.jsonl").read_text(encoding="utf-8").splitlines():
    if line.strip():
        d = json.loads(line)
        counts[d["term"]] = d["count"]
for line in (cls_dir / "标注结果_2000批.jsonl").read_text(encoding="utf-8").splitlines():
    if line.strip():
        d = json.loads(line)
        if d.get("label"):
            labels[d["term"]] = d["label"]
for t, l in json.loads((cls_dir / "标注修正.json").read_text(encoding="utf-8")).items():
    if t in counts:
        labels[t] = l

by = defaultdict(list)
for t, l in labels.items():
    by[l].append((t, counts[t]))

import csv
out = ROOT / "FineTuning/Outputs/词表三类清单_2000批.csv"
out.parent.mkdir(parents=True, exist_ok=True)
with open(out, "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["类别", "技能词", "出现岗位数"])
    n = 0
    for l in ["硬技能", "软技能", "剔除"]:
        for t, c in sorted(by[l], key=lambda x: -x[1]):
            w.writerow([l, t, c])
            n += 1
print(f"{n} 行 → {out}")

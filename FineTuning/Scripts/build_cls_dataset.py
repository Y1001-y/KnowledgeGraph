#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_cls_dataset.py — 词表 + 云端标注 → 分类器训练集/测试集

口径: 三分类（0=硬技能 1=软技能 2=剔除），按标签分层抽样 90/10 切分（seed=3407），
保证训练/测试各类比例一致。词表与标注都已去重，天然无泄漏。

用法:
  python FineTuning/Scripts/build_cls_dataset.py \
      --terms "FineTuning/Datasets/Processed/分类器/词表_2000批.jsonl" \
      --labels "FineTuning/Datasets/Processed/分类器/标注结果_2000批.jsonl" \
      --outdir "FineTuning/Datasets/Processed/分类器"
输出: train_cls.jsonl / test_cls.jsonl（{"text": 词, "label": 0|1|2}）+ 划分说明.txt
"""

import argparse
import json
import random
from collections import Counter
from pathlib import Path

LABEL2ID = {"硬技能": 0, "软技能": 1, "剔除": 2}
ID2LABEL = {v: k for k, v in LABEL2ID.items()}
SEED, TEST_RATIO = 3407, 0.10


def main():
    ap = argparse.ArgumentParser(description="标注结果 → 分类器 train/test jsonl")
    ap.add_argument("--terms", required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--overrides", default=None,
                    help="人工修正 json（term→标签），默认取 outdir/标注修正.json")
    args = ap.parse_args()

    counts = Counter()
    for line in Path(args.terms).read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            counts[d["term"]] = d["count"]

    label_of, n_none = {}, 0
    for line in Path(args.labels).read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            if d.get("label") in LABEL2ID:
                label_of[d["term"]] = LABEL2ID[d["label"]]
            else:
                n_none += 1

    # 人工修正覆盖（云端标注的误杀/不一致，如 MES/WMS/标注类词）
    ov_path = Path(args.overrides) if args.overrides else Path(args.outdir) / "标注修正.json"
    n_ov = 0
    if ov_path.exists():
        for t, lb in json.loads(ov_path.read_text(encoding="utf-8")).items():
            if t in counts and lb in LABEL2ID:
                label_of[t] = LABEL2ID[lb]
                n_ov += 1
    if n_ov:
        print(f"已应用人工修正 {n_ov} 项（{ov_path.name}）")

    items = [(t, counts[t], label_of[t]) for t in label_of if t in counts]
    print(f"有标签且在词表中的词 {len(items)} 个；标注解析失败 {n_none} 个；"
          f"词表有但没标上的 {len(counts) - len(items)} 个（可重跑 label_terms.py 续补）")

    # 分层抽样切分
    by_label: dict[int, list] = {}
    for t, c, y in items:
        by_label.setdefault(y, []).append((t, c, y))
    rng = random.Random(SEED)
    train, test = [], []
    for y, pool in sorted(by_label.items()):
        rng.shuffle(pool)
        k = max(1, round(len(pool) * TEST_RATIO))
        test += pool[:k]
        train += pool[k:]

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    for name, split in (("train_cls.jsonl", train), ("test_cls.jsonl", test)):
        with open(outdir / name, "w", encoding="utf-8", newline="\n") as fo:
            for t, c, y in split:
                fo.write(json.dumps({"text": t, "label": y, "count": c},
                                    ensure_ascii=False) + "\n")

    dist_t = Counter(y for _, _, y in train)
    dist_v = Counter(y for _, _, y in test)
    lines = [
        f"切分 seed={SEED}，测试比 {TEST_RATIO:.0%}，分层按标签",
        f"训练集 {len(train)} 条：" + "、".join(f"{ID2LABEL[y]} {dist_t[y]}" for y in sorted(dist_t)),
        f"测试集 {len(test)} 条：" + "、".join(f"{ID2LABEL[y]} {dist_v[y]}" for y in sorted(dist_v)),
        "标签映射：" + "、".join(f"{v}={k}" for k, v in LABEL2ID.items()),
    ]
    (outdir / "划分说明.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

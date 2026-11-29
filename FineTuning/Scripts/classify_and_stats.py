#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
classify_and_stats.py — 本地分类 + 频次统计（管线的最终一环）

输入云端清洗好的 result.jsonl（可用任意批次的组合），本地 roberta 分类器
给每个技能词定类（硬技能/软技能/剔除），输出频次统计 Excel：
  sheet1 硬技能频次：技能、出现岗位数、占岗位比（只出按频次排序的前 50%）
  sheet2 软技能频次：同上
  sheet3 岗位明细：job_id、岗位名称、技能、定类、批次

用法（本地/WSL 均可）:
  python FineTuning/Scripts/classify_and_stats.py \
      --results "Cleaning/out/014-Qwen3-14B-1000-result.jsonl" \
                "Cleaning/out/016-Qwen3-14B-1000-result.jsonl" \
      --model   "FineTuning/Outputs/roberta-cls-skills" \
      --out     "FineTuning/Outputs/技能分类统计_2000批.xlsx"

※ 未装 torch 时降级：只用黑名单口径出统计并提示（分类列标"未分类"）。
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "Cleaning" / "scripts"))
from run_extract import _norm, _nfkc  # noqa: E402  复用同一套归一化键，保证词对得上

TOP_KEEP_RATIO = 0.5                # 用户口径：频次表只出热门的前 50%


def predict_labels(terms: list, model_dir: str) -> dict:
    """唯一词批量推理，返回 {norm: 类别}。无 torch 时返回全 None。"""
    try:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
    except ImportError:
        print("※ 未安装 torch/transformers，分类列降级为“未分类”，只出黑名单口径统计")
        return {}
    tok = AutoTokenizer.from_pretrained(model_dir)
    model = AutoModelForSequenceClassification.from_pretrained(model_dir)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model.to(device).eval()
    labels = json.loads((Path(model_dir) / "label_map.json").read_text(encoding="utf-8"))["labels"]

    result = {}
    bs = 256
    with torch.no_grad():
        for i in range(0, len(terms), bs):
            enc = tok(terms[i:i + bs], truncation=True, max_length=32,
                      padding=True, return_tensors="pt").to(device)
            pred = model(**enc).logits.argmax(-1).tolist()
            for t, p in zip(terms[i:i + bs], pred):
                result[t] = labels[p]
    return result


def main():
    ap = argparse.ArgumentParser(description="清洗结果 → 分类 → 频次统计")
    ap.add_argument("--results", nargs="+", required=True, help="一个或多个 result.jsonl")
    ap.add_argument("--model", required=True, help="训练好的分类器目录")
    ap.add_argument("--out", required=True, help="输出 xlsx（或 csv）路径")
    args = ap.parse_args()

    # ---- 1. 收集唯一词（分类器吃唯一词，一次推理全局复用）----
    jobs, uniq = [], {}
    for rp in map(Path, args.results):
        for line in rp.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            res = json.loads(line)
            if res["status"] != "成功":
                continue
            terms, seen = [], set()
            for s in res["skills"]:
                s = _nfkc(s).strip()
                k = _norm(s)
                if k and k not in seen:
                    seen.add(k)
                    terms.append((s, k))
                    uniq.setdefault(k, s)
            jobs.append((res["job_id"], res["skills"], terms))
    print(f"岗位 {len(jobs)} 条，唯一词 {len(uniq)} 个")

    # ---- 2. 本地分类 ----
    model_dir = Path(args.model)
    label_of = predict_labels(list(uniq.keys()), str(model_dir)) if model_dir.exists() else {}
    if model_dir.exists():
        from collections import Counter
        dist = Counter(label_of.values())
        print("分类分布：" + "、".join(f"{k} {v}" for k, v in dist.most_common()))
    else:
        raise SystemExit(f"分类器目录不存在：{model_dir}（先跑 train_classifier.py）")

    # ---- 3. 频次统计（分类口径）----
    freq = defaultdict(int)                     # (类别, term) → 出现岗位数
    n_removed = 0
    detail = []
    for jid, _, terms in jobs:
        for surface, k in terms:
            lb = label_of.get(k, "未分类")
            if lb == "剔除":
                n_removed += 1
                detail.append([jid, surface, lb])
                continue
            freq[(lb, surface)] += 1
            detail.append([jid, surface, lb])
    n_total = sum(len(t) for _, _, t in jobs)

    # ---- 4. 输出 ----
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from openpyxl import Workbook
    except ImportError:
        out_path = out_path.with_suffix(".csv")
        import csv
        with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["类别", "技能", "出现岗位数"])
            for (lb, t), c in sorted(freq.items(), key=lambda x: (-x[1], x[0][0])):
                w.writerow([lb, t, c])
        print(f"未装 openpyxl，降级输出 CSV：{out_path}")
        return

    wb = Workbook()
    ws_d = wb.active
    ws_d.title = "岗位明细"
    ws_d.append(["job_id", "技能", "定类"])
    for row in detail:
        ws_d.append(row)

    n_jobs = len(jobs)
    for li, cat in enumerate(("硬技能", "软技能"), start=2):
        items = sorted(((t, c) for (lb, t), c in freq.items() if lb == cat),
                       key=lambda x: -x[1])
        keep = items[:max(1, round(len(items) * TOP_KEEP_RATIO))]
        ws = wb.create_sheet(f"{cat}频次")
        ws.append(["技能", "出现岗位数", "占岗位比"])
        for t, c in keep:
            ws.append([t, c, f"{c / n_jobs:.1%}"])
        ws.column_dimensions["A"].width = 30
        for col in ("B", "C"):
            ws.column_dimensions[col].width = 12
        print(f"{cat}：{len(items)} 个词，输出前 50% 共 {len(keep)} 个（Top3: "
              + "、".join(f'{t}({c})' for t, c in keep[:3]) + "）")

    wb.save(out_path)
    print(f"\n共 {n_total} 个技能实例，分类器剔除 {n_removed} 个；统计已输出：{out_path}")


if __name__ == "__main__":
    main()

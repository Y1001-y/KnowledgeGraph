#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_terms.py — 汇总清洗批次的完整技能词表（分类器训练的原料）

从多个 result.jsonl 还原 kept+dropped+flagged 完整清单，按归一化键去重，
统计每个词的出现岗位数，输出词表 jsonl：
  {"term": 展示写法, "norm": 归一化键, "count": 出现岗位数,
   "sources": ["014", "016"], "weak": "剔除|待定"}   # weak = 黑名单自动弱标签

用法:
  python FineTuning/Scripts/build_terms.py \
      --results "Cleaning/out/014-Qwen3-14B-1000-result.jsonl" "Cleaning/out/016-Qwen3-14B-1000-result.jsonl" \
      --out "FineTuning/Datasets/Processed/分类器/词表_2000批.jsonl"
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "Cleaning" / "scripts"))
from run_extract import load_blocklist, _norm, _nfkc, BLOCKLIST_FILE  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="清洗结果 → 分类器词表")
    ap.add_argument("--results", nargs="+", required=True, help="一个或多个 result.jsonl")
    ap.add_argument("--out", required=True, help="输出词表 jsonl")
    args = ap.parse_args()

    block_drop, _ = load_blocklist(BLOCKLIST_FILE)
    # norm → {surface: 计数, sources: set}
    inv: dict[str, dict] = {}
    n_jobs = 0
    for rp in map(Path, args.results):
        tag = rp.name.split("-")[0]                     # 批次号：014
        for line in rp.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            res = json.loads(line)
            n_jobs += 1
            raw = list(res["skills"]) + list(res.get("dropped", [])) + list(res.get("flagged", []))
            seen = set()                                # 同一条 JD 内重复只计一次（岗位数口径）
            for s in raw:
                s = _nfkc(s).strip()
                if not s:
                    continue
                k = _norm(s)
                if k in seen:
                    continue
                seen.add(k)
                d = inv.setdefault(k, {"count": 0, "sources": set(), "surfaces": {}})
                d["count"] += 1
                d["sources"].add(tag)
                d["surfaces"][s] = d["surfaces"].get(s, 0) + 1

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n_drop = 0
    with open(out_path, "w", encoding="utf-8", newline="\n") as fo:
        for k, d in sorted(inv.items(), key=lambda x: -x[1]["count"]):
            surface = max(d["surfaces"], key=d["surfaces"].get)   # 用最常见的写法做展示
            weak = "剔除" if k in block_drop else "待定"
            if weak == "剔除":
                n_drop += 1
            fo.write(json.dumps({
                "term": surface, "norm": k, "count": d["count"],
                "sources": sorted(d["sources"]), "weak": weak,
            }, ensure_ascii=False) + "\n")

    total = len(inv)
    print(f"岗位数 {n_jobs}；唯一技能词 {total} 个（黑名单自动判剔除 {n_drop} / 待定 {total - n_drop}）")
    print(f"词表已写入：{out_path}")


if __name__ == "__main__":
    main()

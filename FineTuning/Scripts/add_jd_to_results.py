#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把岗位描述（JD 原文）作为一列补进清洗结果明细 CSV。

背景：
    清洗产物 result.csv 有 job_id / 岗位名称 / 抽取技能等列，但没有 JD 原文；
    JD 原文只存在 sample.txt 里（按 job_id 分块）。本脚本把两者按 job_id 合并，
    输出“含岗位描述”的新 CSV，方便逐条对比“抽取结果 vs 原文”。

原则：
    - 只读原始产物，绝不覆盖 014/016 的 result.csv / sample.txt；
    - 输出到 FineTuning/Outputs/ 下的新文件；
    - 额外输出一个合并 2000 条的总表（带“批次”列），方便训练/测试集对照。

用法：
    python FineTuning/Scripts/add_jd_to_results.py
    python FineTuning/Scripts/add_jd_to_results.py --batches 014 016 --outdir ../Outputs
"""
import argparse
import csv
import re
import sys
from pathlib import Path

csv.field_size_limit(10 ** 7)

# 仓库根目录（本文件位于 <root>/FineTuning/Scripts/）
ROOT = Path(__file__).resolve().parents[2]
CLEAN_OUT = ROOT / "Cleaning" / "out"

BLOCK_RE = re.compile(r"^【第\s*\d+\s*条】")
JOB_RE = re.compile(r"^job_id:\s*(\S+)\s*$")
NAME_RE = re.compile(r"^岗位名称:\s*(.*?)\s*$")


def parse_sample(path: Path) -> dict:
    """按 job_id 解析 sample.txt，返回 {job_id: (岗位名称, JD原文)}。"""
    blocks = {}
    cur_id = None
    cur_name = ""
    jd_lines = []
    in_jd = False

    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        if BLOCK_RE.match(raw):                 # 新块开始
            if cur_id:
                blocks[cur_id] = (cur_name, "\n".join(jd_lines).strip())
            cur_id, cur_name, jd_lines, in_jd = None, "", [], False
            continue
        m = JOB_RE.match(raw)
        if m:
            cur_id = m.group(1)
            continue
        m = NAME_RE.match(raw)
        if m:
            cur_name = m.group(1)
            continue
        if raw.strip() == "JD:":
            in_jd = True
            continue
        if in_jd:
            jd_lines.append(raw)

    if cur_id:
        blocks[cur_id] = (cur_name, "\n".join(jd_lines).strip())
    return blocks


def process_batch(batch: str, outdir: Path) -> tuple:
    """处理一个批次，输出单批明细，返回合并所需的行列表。"""
    csv_path = CLEAN_OUT / f"{batch}-Qwen3-14B-1000-result.csv"
    sample_path = CLEAN_OUT / f"{batch}-Qwen3-14B-1000-sample.txt"
    if not csv_path.exists() or not sample_path.exists():
        print(f"[跳过] {batch}: 找不到 {csv_path.name} 或 {sample_path.name}", file=sys.stderr)
        return []

    jd_map = parse_sample(sample_path)
    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames or []
        rows = list(reader)

    # 把“岗位描述”插在“岗位名称”之后，方便并排对比
    insert_at = fields.index("岗位名称") + 1 if "岗位名称" in fields else 1
    new_fields = fields[:insert_at] + ["岗位描述"] + fields[insert_at:]

    out_rows = []
    missing = 0
    for row in rows:
        jid = row.get("job_id", "")
        jd = jd_map.get(jid, ("", ""))[1]
        if not jd:
            missing += 1
        new_row = {"批次": batch}
        for key, value in row.items():
            new_row[key] = value
        new_row["岗位描述"] = jd.replace("\r\n", "\n")
        out_rows.append(new_row)

    single = outdir / f"{batch}-Qwen3-14B-1000-岗位明细含JD.csv"
    with single.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=new_fields)
        writer.writeheader()
        for row in out_rows:
            writer.writerow({k: row.get(k, "") for k in new_fields})

    print(f"{batch}: {len(rows)} 条，JD 命中 {len(rows) - missing} / 缺失 {missing} → {single.name}")
    return out_rows


def main():
    ap = argparse.ArgumentParser(description="把岗位描述补进清洗结果明细（输出新文件，不覆盖原件）")
    ap.add_argument("--batches", nargs="+", default=["014", "016"], help="批次编号，默认 014 016")
    ap.add_argument("--outdir", default=str(ROOT / "FineTuning" / "Outputs"), help="输出目录")
    args = ap.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    all_rows = []
    fields_union = []
    for batch in args.batches:
        rows = process_batch(batch, outdir)
        all_rows.extend(rows)
        for row in rows:
            for k in row:
                if k not in fields_union:
                    fields_union.append(k)

    if not all_rows:
        print("没有可输出的数据", file=sys.stderr)
        return 1

    # 合并总表：批次列放最前，岗位描述紧跟岗位名称（与单批表一致，方便并排对比）
    merged_fields = ["批次", "job_id", "岗位名称", "岗位描述"] + [
        f for f in fields_union if f not in ("批次", "job_id", "岗位名称", "岗位描述")
    ]
    merged = outdir / "训练集测试集_岗位明细含JD_2000批.csv"
    with merged.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=merged_fields)
        writer.writeheader()
        for row in all_rows:
            writer.writerow({k: row.get(k, "") for k in merged_fields})

    print(f"\n合并总表：{len(all_rows)} 条 → {merged}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_sft_distill.py — 把清洗管线的抽取结果转成 Alpaca 格式 SFT 数据集

数据来源（Cleaning 管线产物）:
  sample.txt   喂给云端模型的原文（含 job_id / 岗位名称 / 候选技能 / JD）
  result.jsonl 抽取结果（job_id → skills；kept+dropped+flagged 可还原完整清单）

口径说明（重要）:
  result.jsonl 里的 skills 是「当次运行时」的规则口径。若黑名单/别名表在
  跑批之后又更新过，这里会用 **当前** 规则重新归一 + 过滤（还原原始清单 →
  NFKC + 别名归一 → 去重 → 黑名单过滤），保证训练标答与统计口径一致。

用法（项目根目录或任意位置）:
  python FineTuning/Scripts/build_sft_distill.py \
      --sample "Cleaning/out/014-Qwen3-14B-1000-sample.txt" \
      --result "Cleaning/out/014-Qwen3-14B-1000-result.jsonl" \
      --out    "FineTuning/Datasets/Processed/训练集/train_sft_技能抽取_蒸馏14B.jsonl"

输出格式（与既有 train_sft_技能抽取.jsonl 同构，Alpaca 三字段）:
  {"instruction": "你是招聘岗位数据清洗器。……", "input": "岗位名称: …\nJD:\n…", "output": "{\"skills\": [...]}"}
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent      # KnowledgeGraph/
sys.path.insert(0, str(ROOT / "Cleaning" / "scripts"))
from run_extract import (                                   # noqa: E402
    load_blocklist, load_alias_map, _norm, _nfkc,
    BLOCKLIST_FILE, ALIAS_FILE,
)

# instruction 与 Cleaning/prompts/extract_skills.md 的任务定义保持同口径（精简版，
# 长规则在微调时烘进权重，不逐条塞进 instruction，避免撑爆 1024 序列长度）
INSTRUCTION = (
    "你是招聘岗位数据清洗器。你的唯一任务：从岗位描述（JD）中，原样抽出该岗位要求的技能项，"
    "按首次出现顺序去重。只输出 JSON：{\"skills\": [\"技能1\", \"技能2\", ...]}，不要输出任何解释。"
)

BLOCK_SPLIT = re.compile(r"^【第 \d+ 条】\s*$", re.M)


def parse_sample(path: Path) -> dict:
    """sample.txt → {job_id: 用户消息正文（去掉 job_id 行）}"""
    raw = path.read_text(encoding="utf-8-sig")
    out = {}
    for block in BLOCK_SPLIT.split(raw)[1:]:
        lines = [ln for ln in block.splitlines() if ln.strip() and not set(ln) <= {"-"}]
        if not lines:
            continue
        m = re.match(r"^job_id:\s*(\S+)\s*$", lines[0])
        if not m:
            print(f"  ! 跳过无法解析的块（首行不是 job_id）：{lines[0][:40]}")
            continue
        out[m.group(1)] = "\n".join(lines[1:]).strip()
    return out


def refilter(skills_all: list, alias_index: dict, block_drop: set) -> list:
    """用当前规则重建：NFKC + 别名归一 → 去重 → 黑名单过滤"""
    normalized = []
    for s in skills_all:
        s = _nfkc(s).strip()
        if s:
            normalized.append(alias_index.get(_norm(s), s))
    seen, deduped = set(), []
    for s in normalized:
        if s not in seen:
            seen.add(s)
            deduped.append(s)
    return [s for s in deduped if _norm(s) not in block_drop]


def main():
    ap = argparse.ArgumentParser(description="清洗结果 → Alpaca SFT jsonl")
    ap.add_argument("--sample", required=True, help="Cleaning/out/xxx-sample.txt")
    ap.add_argument("--result", required=True, help="Cleaning/out/xxx-result.jsonl")
    ap.add_argument("--out", required=True, help="输出 jsonl 路径")
    args = ap.parse_args()

    sample_path, result_path, out_path = map(Path, (args.sample, args.result, args.out))
    if not sample_path.exists():
        raise SystemExit(f"样本文件不存在：{sample_path}")
    if not result_path.exists():
        raise SystemExit(f"结果文件不存在：{result_path}")

    texts = parse_sample(sample_path)
    block_drop, block_flag = load_blocklist(BLOCKLIST_FILE)
    alias_index = load_alias_map(ALIAS_FILE)
    print(f"样本解析：{len(texts)} 条；当前规则：drop {len(block_drop)} / 别名 {len(alias_index)}")

    n_ok, n_fail, n_missing, total_skills = 0, 0, 0, 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as fo:
        for line in result_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            res = json.loads(line)
            jid = res["job_id"]
            if res["status"] != "成功":
                n_fail += 1
                print(f"  ! {jid} 状态异常（{res['status']}），已跳过")
                continue
            if jid not in texts:
                n_missing += 1
                print(f"  ! {jid} 在 sample.txt 中找不到对应原文，已跳过")
                continue
            # 还原完整清单：kept + dropped + flagged，再用当前规则重过滤
            raw = list(res["skills"]) + list(res.get("dropped", [])) + list(res.get("flagged", []))
            skills = refilter(raw, alias_index, block_drop)
            total_skills += len(skills)
            fo.write(json.dumps({
                "instruction": INSTRUCTION,
                "input": texts[jid],
                "output": json.dumps({"skills": skills}, ensure_ascii=False),
            }, ensure_ascii=False) + "\n")
            n_ok += 1

    print(f"\n完成：{n_ok} 条 → {out_path}")
    print(f"  跳过：失败 {n_fail} / 缺原文 {n_missing}；技能总数 {total_skills}（均 {total_skills / max(n_ok,1):.1f} 项/条）")


if __name__ == "__main__":
    main()

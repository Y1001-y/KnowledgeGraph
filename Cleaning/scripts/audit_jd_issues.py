#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""综合审计：JD 与抽取结果的四类问题（只读，不改产物）。

1. 具体标注类型词漏抽（含康熙部首错字，如「图⽚标注」→ NFKC 归一后再匹配）
2. 跨批次重复 JD（训练 014 / 测试 016 之间若重复，测试集指标不可信）
3. 「候选技能成了输出上限」假设：模型输出是否几乎是候选的子集
4. 部首错字词出现频次（JD 原文里的 ⽚/⽬/⼈ 等康熙部首）

用法：python Cleaning/scripts/audit_jd_issues.py 014 016
"""
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "Cleaning" / "out"

ANNOT = ["图片标注", "点云标注", "语音标注", "视频标注", "文本标注", "数据标注",
         "3D标注", "2D标注", "图像标注", "音频标注", "语义分割标注", "区域标注",
         "描点标注", "标框标注", "地图标注"]
BLOCK_RE = re.compile(r"^【第\s*\d+\s*条】")
JOB_RE = re.compile(r"^job_id:\s*(\S+)\s*$")


def norm(s: str) -> str:
    """NFKC：康熙部首/全角 → 常规字；去掉空白便于比对。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s))


def parse_samples(path):
    result = {}
    cur_id, cands, jd, in_jd = None, [], [], False
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        if BLOCK_RE.match(raw):
            if cur_id:
                result[cur_id] = (cands, "\n".join(jd))
            cur_id, cands, jd, in_jd = None, [], [], False
            continue
        m = JOB_RE.match(raw)
        if m:
            cur_id = m.group(1)
            continue
        if raw.startswith("【候选技能】"):
            cands = [unicodedata.normalize("NFKC", x.strip()) for x in raw[len("【候选技能】"):].split(";") if x.strip()]
            continue
        if raw.strip() == "JD:":
            in_jd = True
            continue
        if in_jd:
            jd.append(raw)
    if cur_id:
        result[cur_id] = (cands, "\n".join(jd))
    return result


def main():
    batches = sys.argv[1:] or ["014", "016"]
    all_rows = []   # (batch, jid, cands, jd, skills)

    for batch in batches:
        sp = OUT / f"{batch}-Qwen3-14B-1000-sample.txt"
        rp = OUT / f"{batch}-Qwen3-14B-1000-result.jsonl"
        if not sp.exists() or not rp.exists():
            print(f"[跳过] {batch}", file=sys.stderr)
            continue
        samples = parse_samples(sp)
        for line in rp.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            jid = r["job_id"]
            if jid not in samples:
                continue
            cands, jd = samples[jid]
            all_rows.append((batch, jid, cands, jd, set(r.get("skills", []))))

    print(f"共扫描 {len(all_rows)} 条岗位\n")

    # 1. 标注类型词漏抽（NFKC 后匹配）
    miss = Counter(); hit = Counter(); miss_sample = {}
    for batch, jid, cands, jd, skills in all_rows:
        jdn = norm(jd)
        skn = {norm(s) for s in skills}
        for term in ANNOT:
            if term not in jdn:
                continue
            if term in skn:
                hit[term] += 1
            else:
                miss[term] += 1
                if term not in miss_sample:
                    pos = jdn.find(term)
                    miss_sample[term] = (batch, jid, ";".join(cands), jdn[max(0,pos-25):pos+len(term)+10])
    print("=== 1. 标注类型词漏抽（NFKC 归一化后）===")
    print(f"{'词':<10}{'JD出现':>7}{'抽出':>7}{'漏抽':>7}{'漏抽率':>8}")
    for term in ANNOT:
        n = hit[term] + miss[term]
        if n:
            print(f"{term:<10}{n:>7}{hit[term]:>7}{miss[term]:>7}{miss[term]/n:>8.0%}")
    print("\n漏抽样本:")
    for term, (b, j, c, ctx) in miss_sample.items():
        print(f"  {term:8} {b}/{j} 候选=[{c}] …{ctx}…")

    # 2. 跨批次重复 JD
    by_hash = defaultdict(list)
    for batch, jid, cands, jd, skills in all_rows:
        by_hash[norm(jd)].append((batch, jid))
    dups = [v for v in by_hash.values() if len(v) > 1]
    cross = [v for v in dups if len({x[0] for x in v}) > 1]
    print(f"\n=== 2. 重复 JD ===\n完全相同 JD 组数 {len(dups)}，其中跨批次重复 {len(cross)} 组")
    for group in cross[:10]:
        print("  ", " ↔ ".join(f"{b}/{j}" for b, j in group))

    # 3. 候选技能是否为输出上限
    n_with_cands = 0; n_subset = 0; n_outside = 0
    for batch, jid, cands, jd, skills in all_rows:
        if not cands:
            continue
        n_with_cands += 1
        cset = {norm(x) for x in cands}
        outside = {s for s in skills if norm(s) not in cset}
        if outside:
            n_outside += 1
        else:
            n_subset += 1
    if n_with_cands:
        print(f"\n=== 3. 候选技能约束 ===\n有候选的岗位 {n_with_cands} 条：输出全部落在候选内 {n_subset} ({n_subset/n_with_cands:.0%})，"
              f"输出含候选外技能 {n_outside} ({n_outside/n_with_cands:.0%})")

    # 4. 部首错字
    radical = Counter()
    for batch, jid, cands, jd, skills in all_rows:
        for ch in set(jd):
            if 0x2F00 <= ord(ch) <= 0x2FDF:
                radical[ch] += 1
    if radical:
        print("\n=== 4. JD 中的康熙部首错字 ===")
        for ch, n in radical.most_common(12):
            print(f"  {ch}(U+{ord(ch):04X})→{unicodedata.normalize('NFKC',ch)}  {n} 条")


if __name__ == "__main__":
    main()

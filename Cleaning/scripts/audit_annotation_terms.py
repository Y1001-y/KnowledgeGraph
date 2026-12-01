#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""审计：JD 正文里出现的具体标注类型词，是否被模型抽出。

目的：验证 prompt「候选技能约束」是否导致具体标注类型（图片标注/点云标注/
语音标注/视频标注等）被系统性漏抽，并顺带检查其他常见具体技能词漏抽。

只读 analyze，不改任何产物。输出按漏抽频次排序的统计到 stdout。
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "Cleaning" / "out"

# 关注的具体标注类型词（JD 正文出现时应抽出）
ANNOT = ["图片标注", "点云标注", "语音标注", "视频标注", "文本标注", "数据标注",
         "3D标注", "2D标注", "图像标注", "音频标注", "语义分割标注", "实例标注"]

BLOCK_RE = re.compile(r"^【第\s*\d+\s*条】")
JOB_RE = re.compile(r"^job_id:\s*(\S+)\s*$")


def parse_samples(path):
    """返回 {job_id: (候选技能列表, JD正文)}"""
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
            cands = [x.strip() for x in raw[len("【候选技能】"):].split(";") if x.strip()]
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
    miss = Counter()        # 漏抽词 -> 次数
    hit = Counter()         # 抽出词 -> 次数
    miss_ids = {}           # 词 -> [(batch, job_id, 候选, 上下文片段)]
    total_scanned = 0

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
            skills = set(r.get("skills", []))
            # merged = 被规则过滤的也算"候选端抽到过"，但这里关注模型输出
            total_scanned += 1
            for term in ANNOT:
                if term not in jd:
                    continue
                if term in skills:
                    hit[term] += 1
                else:
                    miss[term] += 1
                    # 取词前后 30 字做上下文
                    pos = jd.find(term)
                    ctx = jd[max(0, pos - 30):pos + len(term) + 15].replace("\n", " ")
                    if term not in miss_ids:
                        miss_ids[term] = []
                    if len(miss_ids[term]) < 5:
                        miss_ids[term].append((batch, jid, ";".join(cands), ctx))

    print(f"扫描 {total_scanned} 条岗位，JD 中具体标注类型词统计：\n")
    print(f"{'词':<12}{'JD出现':>8}{'抽出':>8}{'漏抽':>8}  漏抽率")
    for term in ANNOT:
        n = hit[term] + miss[term]
        if n == 0:
            continue
        print(f"{term:<12}{n:>8}{hit[term]:>8}{miss[term]:>8}  {miss[term]/n:>6.0%}")

    print("\n=== 漏抽样本（每词最多 5 条）===")
    for term, items in miss_ids.items():
        print(f"\n【{term}】漏抽 {miss[term]} 次")
        for batch, jid, cands, ctx in items:
            print(f"  {batch}/{jid} 候选=[{cands}]")
            print(f"    …{ctx}…")


if __name__ == "__main__":
    main()

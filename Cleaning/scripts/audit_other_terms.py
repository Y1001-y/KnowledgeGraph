#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""审计：除标注类型词外，JD 中的英文/缩写技术词是否被漏抽。

口径沿用既有检查报告（检查结果-01X-*.md）：
  - 只查英文白名单技术词与工业缩写（中文技能漏抽无法自动检测）
  - 高置信 = 典型技术词/明确技能上下文；低置信 = 可能是语境词或已被中文同义覆盖
  - 大小写不敏感；NFKC 归一（JD 含康熙部首错字）

只读，不改任何产物。输出 CSV 到 FineTuning/Outputs/。
"""
import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "Cleaning" / "out"

# 高置信：出现即应为技能（语言/框架/库/数据库/工具/工业缩写）
HIGH = {
    # 注：ai 归入低置信——JD 里多为领域名（"AI 工具""AI 能力"），prompt 规则 10 禁止抽领域名
    "python", "java", "javascript", "typescript", "c++", "c#", "golang", "go", "rust", "kotlin",
    "swift", "php", "ruby", "scala", "matlab", "r", "sql", "mysql", "postgresql", "postgres",
    "oracle", "sqlite", "mongodb", "redis", "memcached", "elasticsearch", "es",
    "linux", "windows", "unix", "centos", "ubuntu", "docker", "kubernetes", "k8s", "jenkins",
    "git", "svn", "github", "gitlab", "nginx", "apache", "tomcat", "ansible", "terraform",
    "vue", "react", "angular", "jquery", "node", "nodejs", "npm", "webpack", "vite",
    "spring", "springboot", "springcloud", "django", "flask", "fastapi", "express", ".net",
    "tensorflow", "pytorch", "keras", "scikit-learn", "sklearn", "pandas", "numpy", "scipy",
    "opencv", "halcon", "matlab", "ros", "ros2", "plc", "scada", "mes", "erp", "wms", "plm",
    "crm", "oa", "sap", "cad", "solidworks", "catia", "ug", "nx", "proe", "autocad",
    "excel", "word", "ppt", "office", "wps", "visio", "project",
    "aws", "azure", "gcp", "阿里云", "腾讯云", "huaweicloud",
    "html", "css", "html5", "css3", "xml", "json", "api", "restful", "graphql", "grpc",
    "selenium", "jmeter", "postman", "pytest", "junit", "appium", "loadrunner",
    "hadoop", "hive", "spark", "flink", "kafka", "hbase", "clickhouse", "doris", "flume",
    "tableau", "powerbi", "powerbi", "sas", "spss",
    "figma", "sketch", "ps", "pr", "ae", "3dmax", "maya", "blender",
    "autocad", "proe", "solidworks", "catia", "ug", "ansys", "adams",
    "plc", "变频器", "伺服", "触摸屏", "hmi", "scada", "dcs", "组态",
}
# 低置信：可能是语境/公司/产品/一般缩写，需人工确认
LOW = {
    "llm", "nlp", "cv", "ai", "ml", "dl", "agv", "amr", "iot", "iiot", "5g", "6g",
    "ar", "vr", "xr", "mr", "seo", "sem", "crm", "bpm", "oa", "bi", "ui", "ux",
    "dm", "pm", "qa", "qc", "ie", "pe", "rd", "ceo", "cto", "cfo", "hr",
    "b2b", "b2c", "o2o", "saas", "paas", "iaas", "devops", "ci", "cd", "ci/cd",
    "etl", "olap", "oltp", "mpp", "rpc", "mq", "cdn", "dns", "tcp", "udp", "http", "https",
    "gpu", "cpu", "fpga", "mcu", "soc", "dsp", "ram", "rom", "ssd", "hdd",
    "git", "svn", "idea", "pycharm", "vscode", "eclipse", "jupyter",
    "labview", "keil", "proteus", "multisim", "altium", "ad", "eplan",
}
# 噪声：出现这些上下文时，英文词多半是语境而非技能
NOISE_CTX = ("公司", "有限公司", "集团", "科技有限", "地址", "电话", "邮箱", "联系", "http", "www", "@")

BLOCK_RE = re.compile(r"^【第\s*\d+\s*条】")
JOB_RE = re.compile(r"^job_id:\s*(\S+)\s*$")
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#.\-]{1,20}")


def norm(s):
    return unicodedata.normalize("NFKC", s)


def parse_samples(path):
    result = {}
    cur_id, name, cands, jd, in_jd = None, "", [], [], False
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        if BLOCK_RE.match(raw):
            if cur_id:
                result[cur_id] = (name, cands, "\n".join(jd))
            cur_id, name, cands, jd, in_jd = None, "", [], [], False
            continue
        m = JOB_RE.match(raw)
        if m:
            cur_id = m.group(1)
            continue
        if raw.startswith("岗位名称:"):
            name = raw[len("岗位名称:"):].strip()
            continue
        if raw.startswith("【候选技能】"):
            cands = [norm(x.strip()) for x in raw[len("【候选技能】"):].split(";") if x.strip()]
            continue
        if raw.strip() == "JD:":
            in_jd = True
            continue
        if in_jd:
            jd.append(raw)
    if cur_id:
        result[cur_id] = (name, cands, "\n".join(jd))
    return result


def main():
    batches = sys.argv[1:] or ["014", "016"]
    rows = []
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
            name, cands, jd = samples[jid]
            jdn = norm(jd)
            skills = {norm(s).lower() for s in r.get("skills", [])}
            # 已过滤的也算"候选端抽到过"，不算漏抽
            for s in r.get("dropped", []) + r.get("flagged", []):
                skills.add(norm(s).lower())
            candset = {c.lower() for c in cands}

            found = set(WORD_RE.findall(jdn))
            for w in found:
                lw = w.lower().rstrip(".")
                in_cands = lw in candset or any(lw in c or c in lw for c in candset if len(c) > 2)
                if lw in HIGH:
                    conf = "高"
                elif lw in LOW or in_cands:
                    # 候选技能列里有点名却没抽出来 → 硬证据，升为高置信
                    conf = "高" if in_cands else "低"
                else:
                    continue
                # 已抽出（完全匹配）
                if lw in skills:
                    continue
                # 同义覆盖：抽了 MySQL/SQL Server/SQL语句 就不单算 SQL 漏抽
                covered_by = ""
                for s in skills:
                    if len(lw) > 2 and (lw in s or s in lw):
                        covered_by = s
                        break
                if covered_by:
                    continue
                # 噪声上下文过滤
                pos = jdn.lower().find(lw)
                ctx = jdn[max(0, pos - 40):pos + len(w) + 25].replace("\n", " ")
                if any(n in ctx for n in NOISE_CTX) and conf == "低":
                    continue
                rows.append({
                    "批次": batch, "job_id": jid, "岗位名称": name,
                    "置信度": conf, "疑似漏抽词": w,
                    "候选技能点名": "是" if in_cands else "否",
                    "上下文": ctx,
                    "已抽技能": "、".join(r.get("skills", [])),
                })

    # 统计
    c = Counter((x["置信度"], x["疑似漏抽词"].lower()) for x in rows)
    print(f"共发现 {len(rows)} 处疑似漏抽（高 {sum(1 for x in rows if x['置信度']=='高')} / "
          f"低 {sum(1 for x in rows if x['置信度']=='低')}）")
    print("\n高频疑似漏抽词 Top30:")
    for (conf, w), n in c.most_common(30):
        print(f"  [{conf}] {w:<18} {n}")

    # 输出 CSV
    dest = ROOT / "FineTuning" / "Outputs" / "非标注词漏抽审计_014_016.csv"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["批次", "job_id", "岗位名称", "置信度", "疑似漏抽词", "候选技能点名", "上下文", "已抽技能"])
        writer.writeheader()
        for x in sorted(rows, key=lambda r: (r["置信度"] != "高", -c[(r["置信度"], r["疑似漏抽词"].lower())])):
            writer.writerow(x)
    print(f"\nCSV → {dest}")


if __name__ == "__main__":
    main()

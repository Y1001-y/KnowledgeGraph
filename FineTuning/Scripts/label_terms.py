#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
label_terms.py — 用云端 Qwen3-14B 给技能词表打三分类标签（一次性标注作业）

任务定义（与用户确认的口径一致）:
  硬技能  专业技能：编程语言、框架、数据库、工具、技术、方法论、证书……"我会___"说得通的具体技术
  软技能  素养型：沟通、责任心、抗压、学习、执行、守时……能力与素质描述
  剔除    不是技能：任务词（数据检查）、经历（3年经验）、福利实物、领域名（自动驾驶）、
          公司产品名、考核指标（KPI）、学历年限……

特性:
  · 每 40 个词一批，对齐用序号不用词面，避免 JSON 对不齐
  · 每批立即追加落盘（断点续跑：重跑自动跳过已标注词）
  · 429/5xx 指数退避重试，与 Cleaning 管线同一套重试口径
  ※ 本脚本只做标注，不读写 Cleaning/ 的任何规则与代码

用法:
  python FineTuning/Scripts/label_terms.py \
      --terms  "FineTuning/Datasets/Processed/分类器/词表_2000批.jsonl" \
      --out    "FineTuning/Datasets/Processed/分类器/标注结果_2000批.jsonl"
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "Cleaning" / "scripts"))
from run_extract import resolve_api_key, OPENER  # noqa: E402  只复用密钥与免代理 opener

MODEL   = "Qwen/Qwen3-14B"          # 与清洗同一教师模型，口径一致
BASE_URL = "https://api.siliconflow.cn/v1"
BATCH   = 40
TEMPERATURE = 0.0
TIMEOUT, MAX_RETRY, RETRY_BASE = 60, 5, 2.0

LABELS = ["硬技能", "软技能", "剔除"]

SYSTEM_PROMPT = """你是技能词分类器。对给定的每个词，从三类中选一个：
- 硬技能：具体的专业技术，"我会/我掌握___"说得通。例：Python、MySQL、PLC、点云语义分割、Scrum、电工证、Excel、MES。
- 软技能：素养型能力与素质，非具体技术。例：沟通能力、责任心、抗压能力、学习能力、执行力、细心、团队合作、英语读写。
- 剔除：不是技能。任务/职责动作（数据检查、完成评审）、经历年限（3年经验）、福利实物（五险一金、零食）、
  领域名（自动驾驶、机器人）、公司产品名（ChatGPT、ABB）、考核指标（KPI、标注准确率）、学历学位（本科）。
只输出 JSON，不要解释。"""


def call_api(api_key: str, user_text: str) -> str:
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_text},
        ],
        "temperature": TEMPERATURE,
        "response_format": {"type": "json_object"},
        "enable_thinking": False,
    }
    req = urllib.request.Request(
        BASE_URL.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    last = None
    for attempt in range(1, MAX_RETRY + 1):
        try:
            with OPENER.open(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:150]}"
            retryable = e.code in (429, 500, 502, 503, 504)
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError,
                json.JSONDecodeError, KeyError) as e:   # OSError 覆盖连接重置(10054)
            last = f"{type(e).__name__}: {e}"
            retryable = True
        if retryable and attempt < MAX_RETRY:
            wait = RETRY_BASE * (2 ** (attempt - 1))
            print(f"    第 {attempt} 次失败（{last}），{wait:.0f}s 后重试", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"重试 {MAX_RETRY} 次仍失败：{last}")


def parse_labels(raw: str, batch_terms: list) -> list:
    """解析模型返回，按序号对齐；坏行填 None 等人工兜底。"""
    txt = raw.strip()
    import re
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt).strip()
    data = json.loads(txt)
    items = data.get("labels", [])
    by_idx = {}
    for it in items:
        if isinstance(it, dict) and isinstance(it.get("i"), int) and it.get("label") in LABELS:
            by_idx[it["i"]] = it["label"]
    return [by_idx.get(i) for i in range(1, len(batch_terms) + 1)]


def main():
    ap = argparse.ArgumentParser(description="云端标注技能词表（三分类）")
    ap.add_argument("--terms", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    api_key = resolve_api_key()
    if not api_key:
        raise SystemExit("缺少 API Key（同 run_extract.py：脚本顶部/环境变量/.env）")

    terms = []
    for line in Path(args.terms).read_text(encoding="utf-8").splitlines():
        if line.strip():
            terms.append(json.loads(line)["term"])
    print(f"词表 {len(terms)} 个词，每批 {BATCH} 个，共 {(len(terms) + BATCH - 1) // BATCH} 批")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out_path.exists():                      # 断点续跑：跳过已标注词
        for line in out_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                if d.get("label"):             # 空标签行视为未标注，续跑补标
                    done.add(d["term"])
        print(f"已有标注 {len(done)} 个，续跑只补缺的")
    todo = [t for t in terms if t not in done]

    n_ok = n_none = 0
    PASS_MAX = 3                               # 整体最多扫 3 遍：解析失败的词下一遍自动补标
    for pass_no in range(1, PASS_MAX + 1):
        todo = [t for t in terms if t not in done]
        if not todo:
            break
        if pass_no > 1:
            print(f"—— 第 {pass_no} 遍：补标上一遍解析失败的 {len(todo)} 个词 ——")
        n_this = 0
        with open(out_path, "a", encoding="utf-8", newline="\n") as fo:
            for b in range(0, len(todo), BATCH):
                batch = todo[b:b + BATCH]
                listing = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(batch))
                raw = call_api(api_key, f"对下面 {len(batch)} 个词逐个分类，输出 JSON："
                                        f'{{"labels": [{{"i": 序号, "label": "硬技能|软技能|剔除"}}]}}。\n{listing}')
                labels = parse_labels(raw, batch)
                wrote = 0
                for t, lb in zip(batch, labels):
                    if lb:                     # 解析失败的词不落盘，下一遍自动补标
                        fo.write(json.dumps({"term": t, "label": lb}, ensure_ascii=False) + "\n")
                        done.add(t)
                        n_ok += 1
                        wrote += 1
                    else:
                        n_none += 1
                fo.flush()
                n_this += wrote
                print(f"[遍{pass_no} {b + len(batch)}/{len(todo)}] 本批 {wrote}/{len(batch)} 已标注", flush=True)
                time.sleep(1)                  # 温和限速
        if n_this == 0 and pass_no > 1:
            break

    print(f"\n完成：本次标注 {n_ok}，解析失败待人工兜底 {n_none} → {out_path}")


if __name__ == "__main__":
    main()

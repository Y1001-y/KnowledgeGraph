#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
train_classifier.py — 训练 chinese-roberta-wwm-ext 三分类器（硬技能/软技能/剔除）

架构文档 §8.1 的 Stage 3 落地：分类器吃规范名（别名归一后的技能词），
短文本分类，102M 参数，12GB 显存轻松跑。

用法（WSL2，训练 venv 即可，无需 unsloth）:
  source /home/yy/unsloth-work/.venv/bin/activate
  cd /mnt/d/study/KnowledgeGraph/FineTuning/Scripts
  python train_classifier.py \
      --train "../Datasets/Processed/分类器/train_cls.jsonl" \
      --test  "../Datasets/Processed/分类器/test_cls.jsonl" \
      --out   "../Outputs/roberta-cls-skills"

产物: 模型 + tokenizer + 分类映射 → ../Outputs/roberta-cls-skills/
评估: 测试集 macro-F1 + 各类 P/R/F1（沿用老计划"看 macro-F1"的口径）
"""

import argparse
import json
import random
from pathlib import Path

MODEL_NAME = "hfl/chinese-roberta-wwm-ext"     # 102M，架构文档既定选型
LABELS = ["硬技能", "软技能", "剔除"]
SEED = 3407


def load_jsonl(path: Path):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            rows.append((d["text"], int(d["label"])))
    return rows


def main():
    ap = argparse.ArgumentParser(description="roberta 三分类训练")
    ap.add_argument("--train", required=True)
    ap.add_argument("--test", required=True)
    ap.add_argument("--model", default=MODEL_NAME)
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--out", default="../Outputs/roberta-cls-skills")
    ap.add_argument("--oversample-drop", type=int, default=1,
                    help="剔除类过采样倍数，默认1=不采样；设2表示剔除样本复制一份（缓解类别失衡）")
    args = ap.parse_args()

    train_rows, test_rows = load_jsonl(Path(args.train)), load_jsonl(Path(args.test))
    print(f"训练 {len(train_rows)} / 测试 {len(test_rows)}")
    random.Random(SEED).shuffle(train_rows)
    # 剔除类只有约 1400 条（占 1/5），是 macro-F1 短板；按需复制该类样本平衡类别，
    # 测试集绝不参与采样，保证评估口径不变。
    if args.oversample_drop > 1:
        drop_rows = [r for r in train_rows if r[1] == 2]   # 2 = 剔除
        extra = drop_rows * (args.oversample_drop - 1)
        train_rows += extra
        random.Random(SEED).shuffle(train_rows)
        print(f"剔除类过采样 ×{args.oversample_drop}：新增 {len(extra)} 条，训练集共 {len(train_rows)} 条")

    import torch
    from torch.utils.data import Dataset
    from transformers import (AutoModelForSequenceClassification, AutoTokenizer,
                              Trainer, TrainingArguments)
    try:                                       # sklearn 缺失时用手算指标兜底
        from sklearn.metrics import classification_report, f1_score
        HAVE_SK = True
    except ImportError:
        HAVE_SK = False

    tok = AutoTokenizer.from_pretrained(args.model)

    class TermDS(Dataset):
        def __init__(self, rows):
            self.rows = rows
        def __len__(self):
            return len(self.rows)
        def __getitem__(self, i):
            text, label = self.rows[i]
            enc = tok(text, truncation=True, max_length=32, padding="max_length",
                      return_tensors="pt")
            return {**{k: v.squeeze(0) for k, v in enc.items()},
                    "labels": torch.tensor(label)}

    model = AutoModelForSequenceClassification.from_pretrained(
        args.model, num_labels=len(LABELS))

    # 新旧版 transformers 参数名兼容：按 dataclass 字段白名单过滤（踩坑④同款处理）
    from dataclasses import fields as dc_fields
    cfg_kwargs = {
        "output_dir": args.out,
        "per_device_train_batch_size": args.batch,
        "per_device_eval_batch_size": args.batch,
        "num_train_epochs": args.epochs,
        "learning_rate": args.lr,
        "lr_scheduler_type": "cosine",
        "warmup_ratio": 0.1,               # 新版参数名
        "warmup_steps": 10,                # 旧版参数名（二选一被白名单保留）
        "weight_decay": 0.01,
        "logging_steps": 10,
        "save_strategy": "no",
        "report_to": "none",
        "seed": SEED,
        "eval_strategy": "epoch",          # 新版参数名
        "evaluation_strategy": "epoch",    # 旧版参数名（二选一被白名单保留）
    }
    allowed = {f.name for f in dc_fields(TrainingArguments)}
    dropped = sorted(set(cfg_kwargs) - allowed)
    targs = TrainingArguments(**{k: v for k, v in cfg_kwargs.items() if k in allowed})
    if dropped:
        print(f"※ TrainingArguments 不支持的参数已自动丢弃：{dropped}")

    try:                                       # 新版叫 processing_class，旧版叫 tokenizer
        trainer = Trainer(model=model, args=targs, train_dataset=TermDS(train_rows),
                          eval_dataset=TermDS(test_rows), processing_class=tok)
    except TypeError:
        trainer = Trainer(model=model, args=targs, train_dataset=TermDS(train_rows),
                          eval_dataset=TermDS(test_rows), tokenizer=tok)
    trainer.train()

    # ---- 测试集评估：macro-F1 + 分类报告 ----
    preds = trainer.predict(TermDS(test_rows))
    y_true = [y for _, y in test_rows]
    y_pred = preds.predictions.argmax(-1).tolist()
    if HAVE_SK:
        macro = f1_score(y_true, y_pred, average="macro")
        report = classification_report(y_true, y_pred, target_names=LABELS, digits=4)
    else:
        n_cls = len(LABELS)
        tp, fp, fn = [0] * n_cls, [0] * n_cls, [0] * n_cls
        for t, p in zip(y_true, y_pred):
            if t == p:
                tp[t] += 1
            else:
                fp[p] += 1
                fn[t] += 1
        f1s, lines = [], [f"{'类别':<8}{'P':>8}{'R':>8}{'F1':>8}{'样本':>8}"]
        for c in range(n_cls):
            prec = tp[c] / (tp[c] + fp[c]) if tp[c] + fp[c] else 0.0
            rec = tp[c] / (tp[c] + fn[c]) if tp[c] + fn[c] else 0.0
            f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
            f1s.append(f1)
            lines.append(f"{LABELS[c]:<8}{prec:>8.4f}{rec:>8.4f}{f1:>8.4f}{tp[c] + fn[c]:>8}")
        macro = sum(f1s) / n_cls
        report = "\n".join(lines)
    print(f"\n===== 测试集评估（{len(test_rows)} 条）=====")
    print(f"macro-F1: {macro:.4f}")
    print(report)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(out))
    tok.save_pretrained(str(out))
    (out / "label_map.json").write_text(
        json.dumps({"labels": LABELS}, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "eval_report.txt").write_text(
        f"macro-F1: {macro:.4f}\n" + report, encoding="utf-8")
    print(f"模型与评估报告已保存：{out.resolve()}")


if __name__ == "__main__":
    main()

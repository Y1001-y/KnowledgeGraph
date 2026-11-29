#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
train_sft.py — 蒸馏数据 QLoRA 微调（Unsloth，WSL2 + RTX 5070 Ti 12GB）

用法（WSL2 内，用当时的训练 venv）:
  cd /mnt/d/study/KnowledgeGraph/FineTuning/Scripts
  /home/yy/unsloth-work/.venv/bin/python train_sft.py \
      --train "../Datasets/Processed/训练集/train_sft_技能抽取_蒸馏14B.jsonl" \
      --epochs 3

产物: LoRA adapter 落 ../Outputs/qwen3-8b-distill-lora/（不存 optimizer 状态，省磁盘）
可选: --model unsloth/Qwen3-14B-unsloth-bnb-4bit 换 14B 底座，
      但 12GB 显存下 4bit 也只有约 2GB 余量，OOM 就退回 8B。

已内置历史踩坑的兼容处理（见 FineTuning/Docs/训练记录.md）:
  ① model_name= 而非 model_name_or_path；② TRL 新版参数改名（max_length /
  processing_class），按 dataclass 字段白名单过滤跨版本降级；
  ③ Qwen3 chat template 关思考模式；④ train_on_responses_only 只对回复段算 loss。
"""

import argparse
import json
import random
from dataclasses import fields as dc_fields
from pathlib import Path

DEFAULT_MODEL = "unsloth/Qwen3-8B-unsloth-bnb-4bit"    # 12GB 显存实测可跑（8B 4bit 约 7GB）
DEFAULT_OUT   = "../Outputs/qwen3-8b-distill-lora"
MAX_SEQ       = 1024                                    # JD 截断 3000 字 + 输出，1024 token 够用
SEED          = 3407


def load_alpaca(path: Path) -> list:
    """Alpaca 三字段 → messages 列表（instruction+input 拼成 user，output 即 assistant）。"""
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        r = json.loads(line)
        user = r["instruction"]
        if r.get("input"):
            user = user + "\n\n" + r["input"]
        if not r.get("output"):
            print(f"  ! 第 {i} 行 output 为空，跳过")
            continue
        rows.append({"messages": [
            {"role": "user", "content": user},
            {"role": "assistant", "content": r["output"]},
        ]})
    return rows


def main():
    ap = argparse.ArgumentParser(description="Unsloth QLoRA SFT 训练")
    ap.add_argument("--train", required=True, help="训练集 jsonl（Alpaca 格式）")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="底座模型（本地路径或 HF 名）")
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--out", default=DEFAULT_OUT, help="LoRA adapter 输出目录")
    ap.add_argument("--resume", default=None, help="从 checkpoint 续训（传 checkpoint 目录）")
    args = ap.parse_args()

    train_path = Path(args.train)
    if not train_path.exists():
        raise SystemExit(f"训练集不存在：{train_path}")
    rows = load_alpaca(train_path)
    random.Random(SEED).shuffle(rows)
    print(f"训练数据：{len(rows)} 条（已按 seed={SEED} 打乱）")

    from datasets import Dataset
    from unsloth import FastLanguageModel
    from unsloth.chat_templates import train_on_responses_only
    from trl import SFTTrainer, SFTConfig

    # ---- 底座 + LoRA（参数名是 model_name，不是 model_name_or_path —— 踩坑③）----
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=args.model,
        max_seq_length=MAX_SEQ,
        load_in_4bit=True,
    )
    model = FastLanguageModel.get_peft_model(
        model,
        r=16, lora_alpha=32, lora_dropout=0, bias="none",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"],
        use_gradient_checkpointing="unsloth",
        random_state=SEED,
    )
    model.print_trainable_parameters()

    # ---- chat template 关思考模式（踩坑⑤），拼成 text 字段 ----
    texts = []
    for row in rows:
        try:
            t = tokenizer.apply_chat_template(
                row["messages"], tokenize=False,
                add_generation_prompt=False, enable_thinking=False)
        except TypeError:                      # 非 Qwen3 模板无此参数
            t = tokenizer.apply_chat_template(row["messages"], tokenize=False,
                                              add_generation_prompt=False)
        texts.append({"text": t})
    ds = Dataset.from_list(texts)
    print("模板示例（截断 300 字）：\n" + texts[0]["text"][:300].replace("\n", " ⏎ "))

    # ---- SFTConfig：新版 TRL 改名按白名单过滤（踩坑④）----
    cfg_kwargs = {
        "output_dir": args.out,
        "per_device_train_batch_size": 1,
        "gradient_accumulation_steps": 8,
        "num_train_epochs": args.epochs,
        "learning_rate": args.lr,
        "lr_scheduler_type": "cosine",
        "warmup_steps": 10,
        "logging_steps": 5,
        "save_strategy": "no",                 # 只留最终 adapter，不存中间 checkpoint
        "bf16": True,
        "optim": "adamw_8bit",
        "seed": SEED,
        "report_to": "none",
        "dataset_text_field": "text",
        "max_length": MAX_SEQ,                 # TRL 新版参数名
        "max_seq_length": MAX_SEQ,             # TRL 旧版参数名（二选一被白名单保留）
    }
    allowed = {f.name for f in dc_fields(SFTConfig)}
    cfg = SFTConfig(**{k: v for k, v in cfg_kwargs.items() if k in allowed})
    dropped = sorted(set(cfg_kwargs) - allowed)
    if dropped:
        print(f"※ SFTConfig 不支持的参数已自动丢弃：{dropped}")

    # ---- Trainer（tokenizer→processing_class 新版改名，双写兜底）----
    try:
        trainer = SFTTrainer(model=model, processing_class=tokenizer,
                             train_dataset=ds, args=cfg)
    except TypeError:
        trainer = SFTTrainer(model=model, tokenizer=tokenizer,
                             train_dataset=ds, args=cfg)

    # ---- 只对 assistant 回复段算 loss（Qwen2/Qwen3 都是 im_start 模板）----
    trainer = train_on_responses_only(
        trainer,
        instruction_part="<|im_start|>user\n",
        response_part="<|im_start|>assistant\n",
    )

    trainer.train()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(out))
    tokenizer.save_pretrained(str(out))
    print(f"\n训练完成。LoRA adapter 已保存：{out.resolve()}")
    print("下一步：加载 adapter 跑测试集评估（P/R），或合并导出 GGUF 接 Ollama。")


if __name__ == "__main__":
    main()

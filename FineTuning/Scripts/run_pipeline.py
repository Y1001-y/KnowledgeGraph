# -*- coding: utf-8 -*-
"""一键流水线：本地分类器训练 → 分类频次统计。

串联之前两个脚本（同一解释器、同一终端顺序执行）：
  ① train_classifier.py   用 train_cls/test_cls 训练 roberta 三分类
  ② classify_and_stats.py 拿训练好的模型对清洗结果分类并输出频次统计

可选插入错误分析：
  --inspect  训练完先跑 inspect_errors.py 出混淆统计与错误样本，再统计

用法（任何终端直接跑，无需手工激活 venv，脚本自己切环境）：
  python run_pipeline.py                                   # 全默认：训练 + 对 014/016 两批统计
  python run_pipeline.py --epochs 6                        # 训练 6 轮再统计
  python run_pipeline.py --inspect                         # 训练 + 错误分析 + 统计
  python run_pipeline.py --skip-train                      # 不重训，直接用现有模型统计
  python run_pipeline.py --results path/to/xxx-result.jsonl    # 指定清洗批次
"""
import os
import argparse
import subprocess
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# 环境引导：torch/transformers 只装在 WSL 的训练 venv 里，Windows 的 Python 没有。
# 所以脚本启动时先检查：当前用的解释器如果不是那个 venv 的 python，
# 就用 os.execv 把整个进程"无缝替换"成 venv 解释器重新执行（效果等同于
# 先 source activate 再跑脚本，只是这里全自动，用户不用记激活命令）。
# 注意：os.execv 是"替换当前进程"，不会产生后台/子进程残留，输出仍在同一前台窗口。
# ---------------------------------------------------------------------------
# 可用环境变量 KG_TRAIN_PY 覆盖默认路径（便于换环境或做离线测试）
VENV_PY = os.environ.get("KG_TRAIN_PY", "/home/yy/unsloth-work/.venv/bin/python")

def _ensure_venv():
    # 当前解释器已经是 venv 里的 python → 什么都不用做
    # 注意 Windows 路径是反斜杠、WSL 是正斜杠，两边必须归一化后再比较，
    # 否则会误判"还没切换"导致 os.execv 无限自举（实测踩过，务必保留这行）
    if sys.executable.replace("\\", "/").rstrip() == VENV_PY.replace("\\", "/").rstrip():
        return
    # 不在 WSL 里（比如误用 Windows Python 启动）→ venv 文件不存在，给出人话报错
    if not Path(VENV_PY).exists():
        sys.exit("[环境错误] 找不到训练虚拟环境 " + VENV_PY +
                 "。请在本脚本的 WSL 环境下运行（Windows 下请在 WSL 终端/PyCharm WSL 解释器中启动）。")
    print(f"[环境] 当前解释器：{sys.executable}")
    print(f"[环境] 切换到训练虚拟环境：{VENV_PY}（自动激活，无需 source）", flush=True)
    # 替换进程并原样透传所有命令行参数
    os.execv(VENV_PY, [VENV_PY, __file__, *sys.argv[1:]])

_ensure_venv()      # 必须在导入 torch 之前完成环境切换，放在所有业务逻辑最前面

HERE = Path(__file__).resolve().parent          # FineTuning/Scripts
OUT = HERE.parent / "Outputs"                   # FineTuning/Outputs
DATASET = HERE.parent / "Datasets/Processed/分类器"

MODEL_DIR = OUT / "roberta-cls-skills"
TRAIN_JSONL = DATASET / "train_cls.jsonl"
TEST_JSONL = DATASET / "test_cls.jsonl"
# 默认统计对象：014（训练集）+ 016（测试集）两批清洗结果
DEFAULT_RESULTS = [
    HERE.parent.parent / "Cleaning/out/014-Qwen3-14B-1000-result.jsonl",
    HERE.parent.parent / "Cleaning/out/016-Qwen3-14B-1000-result.jsonl",
]


def run(cmd, step):
    print(f"\n{'=' * 62}\n[步骤] {step}\n[命令] {' '.join(str(c) for c in cmd)}\n{'=' * 62}", flush=True)
    ret = subprocess.run([str(c) for c in cmd], cwd=HERE)
    if ret.returncode != 0:
        sys.exit(f"[中止] {step} 失败（退出码 {ret.returncode}），后续步骤不再执行。")
    print(f"[完成] {step}\n", flush=True)


def main():
    ap = argparse.ArgumentParser(description="分类器训练 + 频次统计一键流水线")
    ap.add_argument("--results", nargs="+", default=[str(p) for p in DEFAULT_RESULTS],
                    help="清洗结果 result.jsonl（可多个），默认 014+016 两批")
    ap.add_argument("--epochs", type=int, default=4, help="训练轮数，默认 4")
    ap.add_argument("--oversample-drop", type=int, default=1,
                    help="剔除类过采样倍数（1=不采样，2=复制一份），用于改善剔除类召回")
    ap.add_argument("--stats-out", default=str(OUT / "技能分类统计.xlsx"), help="统计输出文件路径")
    ap.add_argument("--inspect", action="store_true", help="训练后插入错误样本分析")
    ap.add_argument("--skip-train", action="store_true", help="跳过训练，直接用现有模型统计")
    args = ap.parse_args()

    for p in args.results:
        if not Path(p).exists():
            sys.exit(f"[中止] 找不到清洗结果文件：{p}")

    if not args.skip_train:
        if not TRAIN_JSONL.exists() or not TEST_JSONL.exists():
            sys.exit(f"[中止] 数据集缺失：请先运行 build_cls_dataset.py 生成 {TRAIN_JSONL.name} / {TEST_JSONL.name}")
        run([sys.executable, "train_classifier.py",
             "--train", TRAIN_JSONL, "--test", TEST_JSONL,
             "--epochs", args.epochs, "--out", MODEL_DIR,
             "--oversample-drop", args.oversample_drop], "① 训练分类器")

        if args.inspect:
            run([sys.executable, "inspect_errors.py",
                 "--model", MODEL_DIR, "--test", TEST_JSONL], "② 错误样本分析")
    elif not MODEL_DIR.exists():
        sys.exit(f"[中止] 未找到已训练模型 {MODEL_DIR}，不能 --skip-train。")

    stats_out = Path(args.stats_out)
    stats_out.parent.mkdir(parents=True, exist_ok=True)
    run([sys.executable, "classify_and_stats.py",
         "--results", *args.results,
         "--model", MODEL_DIR, "--out", stats_out], "③ 分类频次统计")

    print(f"\n全部完成。统计结果：{stats_out}")


if __name__ == "__main__":
    main()

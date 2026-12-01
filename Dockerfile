# 知识图谱项目：本地分类 + 统计的运行环境
# 用途：把 roberta 三分类推理封装成容器，替代 WSL venv（不依赖 WSL，不污染宿主机）
# 构建：docker build -t kg-cls .
# 运行：docker run --rm -v d:/study/KnowledgeGraph:/workspace kg-cls <python 命令...>

FROM docker.m.daocloud.io/library/python:3.11-slim

WORKDIR /workspace

# pip 走清华源；torch 从 PyTorch 官方 CPU 源装（slim 是 glibc，wheel 可直接用）
# 版本对齐训练环境：torch 2.11.0 + transformers 5.17.0（transformers 5.x 要求 torch>=2.6）
# numpy 锁 <2：torch 2.11 的 CPU wheel 与 numpy 2.x 的 _ARRAY_API 不兼容
RUN pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple \
 && pip install --no-cache-dir torch==2.11.0+cpu --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir "numpy<2" "transformers==5.17.0" openpyxl

# 容器时区与项目一致，避免日志时间偏差
ENV TZ=Asia/Shanghai

# ==============================================================================
# XiaoLing Server (AI 小灵智能硬件语音网关后端) Dockerfile
# 推荐运行时: Python 3.10
# ==============================================================================

FROM python:3.10-slim-bookworm

# 可选构建参数：自定义 PyPI 镜像源与 PyTorch 轮子源（默认使用轻量级 CPU 版 PyTorch）
ARG PIP_INDEX_URL=""
ARG TORCH_INDEX_URL="https://download.pytorch.org/whl/cpu"

# 环境变量设置
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DEBIAN_FRONTEND=noninteractive \
    TZ=Asia/Shanghai

WORKDIR /app

# 1. 安装系统依赖
# - ffmpeg: 音频重采样与格式转换 (pydub / TTS 音频处理)
# - libopus0 & libopus-dev: opuslib_next 编解码依赖
# - build-essential & python3-dev: 原生 C 扩展编译依赖
# - curl & tzdata: 容器健康检查与时区支持
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libopus0 \
    libopus-dev \
    build-essential \
    python3-dev \
    curl \
    tzdata \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

# 2. 优先复制依赖清单与本地离线 wheels 以利用 Docker 层缓存
COPY requirements.txt .
COPY wheels/ ./wheels/

# 3. 安装 PyTorch 与 Torchaudio (默认安装 CPU 版本，大幅缩减镜像体积)
RUN if [ -n "$TORCH_INDEX_URL" ]; then \
        if [ -n "$PIP_INDEX_URL" ]; then \
            pip install --no-cache-dir -i "${PIP_INDEX_URL}" --extra-index-url "${TORCH_INDEX_URL}" torch==2.2.2 torchaudio==2.2.2; \
        else \
            pip install --no-cache-dir --extra-index-url "${TORCH_INDEX_URL}" torch==2.2.2 torchaudio==2.2.2; \
        fi; \
    fi

# 4. 安装其余 Python 依赖
RUN if [ -n "$PIP_INDEX_URL" ]; then \
        pip install --no-cache-dir -i "${PIP_INDEX_URL}" --extra-index-url "${TORCH_INDEX_URL}" -r requirements.txt; \
    else \
        pip install --no-cache-dir --extra-index-url "${TORCH_INDEX_URL}" -r requirements.txt; \
    fi

# 5. 复制应用源码（重型模型已在 .dockerignore 中排除，由宿主机卷挂载提供）
COPY . /app

# 业务运行时环境变量（全面开启离线脱机模式，杜绝所有模型库外网请求与更新探活）
ENV PYTHONPATH=/app/src \
    TOKENIZERS_PARALLELISM=false \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    MODELSCOPE_OFFLINE=1 \
    FUNASR_OFFLINE=1 \
    HF_DATASETS_OFFLINE=1

# 预先创建持久化数据与模型挂载目录占位
RUN mkdir -p /app/storage /data/xiaoling

# 端口暴露：
# - 8010: FastAPI 硬件语音与管理网关 (/dev/*, /pbl/*, /usr/*, /adm/*)
# - 2883: 嵌入式 MQTT Broker 端口 (ESP32 硬件待机与主动通知广播信令通道)
EXPOSE 8010 2883

# 容器健康检查
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -f http://127.0.0.1:${SERVER_PORT:-8010}/pbl/health || exit 1

# 启动 FastAPI + Uvicorn 服务 (workers=1, 禁用底层自动 ping)
CMD ["python", "main.py"]

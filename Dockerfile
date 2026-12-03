FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080 \
    SKIP_MODEL_PRELOAD=1 \
    TF_CPP_MIN_LOG_LEVEL=2 \
    OMP_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    TF_NUM_INTRAOP_THREADS=2 \
    TF_NUM_INTEROP_THREADS=1 \
    YOLO_CONFIG_DIR=/tmp/Ultralytics \
    MPLCONFIGDIR=/tmp/matplotlib

WORKDIR /app

# Runtime system libraries required by OpenCV, PyTorch, and TensorFlow on Debian slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    libsm6 \
    libxext6 \
    libxrender1 \
    && rm -rf /var/lib/apt/lists/*

# Install CPU-only PyTorch wheels first to avoid multi-GB CUDA downloads on Cloud Run
COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt

# Copy backend source and verified model checkpoints using explicit runtime paths
COPY app.py model_loader.py ./
COPY weights/ ./weights/
COPY models/ ./models/

# Ensure runtime directories are writable under non-root user (also compatible with local docker run)
RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/instance /app/uploads \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8080

# Single Gunicorn worker (~1.66 GB RSS when all 4 models are loaded) with 4 threads fits 4 GB RAM safely
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-8080} --workers 1 --threads 4 --timeout 300 --graceful-timeout 30 --access-logfile - --error-logfile - app:app"]

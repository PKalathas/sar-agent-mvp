FROM python:3.10-slim

WORKDIR /workspace

# Install system dependencies for image processing
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    && rm -rf /var/lib/apt/lists/*

# Install CPU-only PyTorch first so ultralytics reuses it instead of pulling CUDA wheels
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir typing_extensions
RUN pip install --no-cache-dir \
    torch torchvision \
    --index-url https://download.pytorch.org/whl/cpu

# Install Python dependencies
RUN pip install --no-cache-dir \
    ultralytics \
    opencv-python \
    pillow \
    numpy \
    redis \
    python-dotenv \
    requests \
    minio \
    fastapi \
    "uvicorn[standard]"

# Install shared package from GitHub
ARG SHARED_REF=bfdf517ae193c461465c36de86ed67fc2cae36fa
RUN pip install --no-cache-dir git+https://github.com/RandomCyberCoder/Agentic-MVP-Shared.git@${SHARED_REF}

# Create models and logs directories
RUN mkdir -p ./models /workspace/logs

# Copy agent code
COPY agents/photo_analysis/*.py ./agents/photo_analysis/
COPY agents/base_agent.py ./agents/base_agent.py
COPY aws/migration/assets/yolov8m.pt ./models/yolov8m.pt

# Public image fixture is separate from the directory-watching input queue.
COPY aws/migration/assets/bus.jpg ./test_assets/bus.jpg
RUN mkdir -p ./input_images

# Set environment
ENV PYTHONPATH=/workspace
ENV REDIS_URL=redis://redis:6379
ENV YOLO_MODEL_PATH=/workspace/models/yolov8m.pt

WORKDIR /workspace

CMD ["python", "-u", "-m", "agents.photo_analysis.main"]

FROM python:3.10-slim

WORKDIR /workspace

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
RUN pip install --no-cache-dir \
    requests \
    redis \
    python-dotenv \
    PyPDF2 \
    google-generativeai \
    fastapi \
    "uvicorn[standard]"

# CPU-only torch — avoids pulling 1 GB of CUDA libraries (GPU not needed for BERT inference)
ARG INSTALL_PROMPT_GUARD=true
RUN if [ "$INSTALL_PROMPT_GUARD" = "true" ]; then \
      pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu && \
      pip install --no-cache-dir "transformers>=4.40"; \
    fi

# Install shared package from GitHub
ARG SHARED_REF=bfdf517ae193c461465c36de86ed67fc2cae36fa
RUN pip install --no-cache-dir git+https://github.com/RandomCyberCoder/Agentic-MVP-Shared.git@${SHARED_REF}

# Copy agent code and security defenses
COPY agents/interview ./agents/interview
COPY agents/base_agent.py ./agents/base_agent.py
COPY security/defenses ./security/defenses
COPY security/__init__.py ./security/__init__.py

# Set environment
ENV PYTHONPATH=/workspace
ENV REDIS_URL=redis://redis:6379
ENV HF_HUB_DISABLE_XET=1

WORKDIR /workspace/agents/interview

CMD ["python", "main.py"]

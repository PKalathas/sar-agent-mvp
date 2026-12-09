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
    google-generativeai \
    fastapi \
    "uvicorn[standard]"

# Use the same messaging package locally and on AWS.
ARG SHARED_REF=bfdf517ae193c461465c36de86ed67fc2cae36fa
RUN pip install --no-cache-dir git+https://github.com/RandomCyberCoder/Agentic-MVP-Shared.git@${SHARED_REF}

# Copy agent code
COPY agents/health ./agents/health
COPY agents/base_agent.py ./agents/base_agent.py

# Set environment
ENV PYTHONPATH=/workspace
ENV REDIS_URL=redis://redis:6379

CMD ["python", "-u", "-m", "agents.health.main"]

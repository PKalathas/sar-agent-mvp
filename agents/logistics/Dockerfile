FROM python:3.10-slim

WORKDIR /workspace

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    && rm -rf /var/lib/apt/lists/*

# Install only necessary dependencies
RUN pip install --no-cache-dir \
    requests \
    redis \
    python-dotenv

# Keep local and AWS tests on the same shared messaging implementation.
ARG SHARED_REF=bfdf517ae193c461465c36de86ed67fc2cae36fa
RUN pip install --no-cache-dir git+https://github.com/RandomCyberCoder/Agentic-MVP-Shared.git@${SHARED_REF}

# Copy agent code
COPY agents/logistics ./agents/logistics
COPY agents/base_agent.py ./agents/base_agent.py
COPY data/inventory_equipment.csv data/inventory_personnel.csv ./data/

# Set environment
ENV PYTHONPATH=/workspace
ENV REDIS_URL=redis://redis:6379

CMD ["python", "-u", "-m", "agents.logistics.main"]

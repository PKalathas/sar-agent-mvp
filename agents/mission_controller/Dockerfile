FROM python:3.10-slim

WORKDIR /workspace

# Install git for pip git+https:// installs
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

# Install dependencies
COPY agents/mission_controller/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install shared package
ARG SHARED_REF=bfdf517ae193c461465c36de86ed67fc2cae36fa
RUN pip install --no-cache-dir git+https://github.com/RandomCyberCoder/Agentic-MVP-Shared.git@${SHARED_REF}

# Copy agent code
COPY agents/mission_controller/ ./agents/mission_controller/

ENV PYTHONPATH=/workspace

CMD ["python", "-u", "-m", "agents.mission_controller.main"]

FROM python:3.10-slim

WORKDIR /workspace

# Geospatial Python dependencies use their published Linux wheels.
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    numpy \
    osmnx \
    networkx \
    geopandas \
    shapely \
    google-generativeai \
    redis \
    python-dotenv \
    fastapi \
    "uvicorn[standard]"

ARG SHARED_REF=bfdf517ae193c461465c36de86ed67fc2cae36fa
RUN pip install --no-cache-dir git+https://github.com/RandomCyberCoder/Agentic-MVP-Shared.git@${SHARED_REF}

COPY agents/path_analysis ./agents/path_analysis
COPY agents/base_agent.py ./agents/base_agent.py
COPY aws/migration/assets/West-Oakland.osm ./test_assets/West-Oakland.osm

ENV PYTHONPATH=/workspace
ENV REDIS_URL=redis://redis:6379
ENV GRAPH_RADIUS_KM=5.0
ENV N_SIMULATIONS=200
ENV TOP_N_RESULTS=30

CMD ["python", "-u", "-m", "agents.path_analysis.main"]

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-v7.txt ./
RUN pip install --no-cache-dir -r requirements-v7.txt

COPY . ./

ENTRYPOINT ["python3", "agent.py"]

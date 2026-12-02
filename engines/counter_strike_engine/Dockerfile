FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app

COPY . /app/counter_strike_engine

ENTRYPOINT ["python3", "-m", "counter_strike_engine.runtime.agent"]


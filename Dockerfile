FROM python:3.12-slim
WORKDIR /app

RUN pip install uv

COPY pyproject.toml .
RUN uv sync --no-dev

COPY src/ src/
COPY data/air_fryer_baselines.json data/air_fryer_baselines.json
COPY data/glycemic_index_table.json data/glycemic_index_table.json
COPY data/ciqual/ data/ciqual/
COPY cli.py .

ENTRYPOINT ["uv", "run", "python", "cli.py"]

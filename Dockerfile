FROM python:3.12-slim
WORKDIR /app

# WeasyPrint runtime dependencies (Pango, Cairo, GdkPixbuf + fonts)
RUN apt-get update && apt-get install -y --no-install-recommends \
      libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b \
      libcairo2 libgdk-pixbuf-2.0-0 shared-mime-info \
      fontconfig fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN pip install uv

COPY pyproject.toml .
RUN uv sync --no-dev

COPY src/ src/
COPY data/air_fryer_baselines.json data/air_fryer_baselines.json
COPY data/glycemic_index_table.json data/glycemic_index_table.json
COPY data/ciqual/ data/ciqual/
COPY cli.py .

ENTRYPOINT ["uv", "run", "python", "cli.py"]

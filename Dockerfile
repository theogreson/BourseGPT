# One image for the three Python services (api, dashboard, loader); docker-compose.yml picks the command.
# Market data is NOT baked in: the loader reads data/ from a read-only mount (TradingView terms, see docs/data_sources.md).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/tmp

WORKDIR /srv/boursegpt

# Dependencies first (cached layer): the extras from pyproject.toml, pinned to requirements.lock
# (the git-hosted ingest dependency is not needed in the image), installed with a stub package.
COPY pyproject.toml requirements.lock ./
RUN grep -v ' @ ' requirements.lock > /tmp/constraints.txt \
 && mkdir -p app && touch app/__init__.py \
 && pip install -c /tmp/constraints.txt ".[dashboard,api,db]" \
 && pip uninstall -y boursegpt && rm -rf app build *.egg-info /tmp/constraints.txt

COPY app ./app
COPY dashboard ./dashboard
RUN pip install --no-deps . && rm -rf build *.egg-info

# Unprivileged user; compose also mounts the root filesystem read-only.
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin boursegpt
USER boursegpt

EXPOSE 8000 8501
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

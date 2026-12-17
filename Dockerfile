# syntax=docker/dockerfile:1.7
# Wipetrail production image: gunicorn + WhiteNoise, PostgreSQL via DATABASE_URL.

ARG PYTHON_VERSION=3.13

FROM python:${PYTHON_VERSION}-slim AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore
WORKDIR /src
RUN python -m venv /opt/venv
COPY requirements.txt .
RUN /opt/venv/bin/pip install -r requirements.txt
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY wipetrail ./wipetrail
RUN /opt/venv/bin/pip install --no-deps .

FROM python:${PYTHON_VERSION}-slim
ARG WIPETRAIL_VERSION=dev
ARG WIPETRAIL_BUILD_NUMBER=""
ARG WIPETRAIL_GIT_SHA=""
ARG WIPETRAIL_BUILD_DATE=""
LABEL org.opencontainers.image.title="Wipetrail" \
      org.opencontainers.image.description="Chain of custody and signed wipe certificates for donated laptops" \
      org.opencontainers.image.source="https://github.com/lobojoel2003/Wipetrail" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later" \
      org.opencontainers.image.version="${WIPETRAIL_VERSION}" \
      org.opencontainers.image.revision="${WIPETRAIL_GIT_SHA}" \
      org.opencontainers.image.created="${WIPETRAIL_BUILD_DATE}"

RUN groupadd --system --gid 10001 wipetrail \
 && useradd --system --uid 10001 --gid wipetrail --home-dir /app --shell /usr/sbin/nologin wipetrail
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=wipetrail.settings \
    WIPETRAIL_STATIC_ROOT=/app/staticfiles
WORKDIR /app
COPY --chmod=0755 docker/entrypoint.sh /app/entrypoint.sh
COPY manage.py /app/manage.py
COPY agent /app/agent

# Stamp the build so every running instance can say exactly what it is.
RUN python - <<PY
import json, pathlib, wipetrail
path = pathlib.Path(wipetrail.__file__).with_name("_build.json")
path.write_text(json.dumps({
    "build_number": "${WIPETRAIL_BUILD_NUMBER}",
    "commit": "${WIPETRAIL_GIT_SHA}",
    "build_date": "${WIPETRAIL_BUILD_DATE}",
}))
PY
RUN DJANGO_SECRET_KEY=collectstatic-only DATABASE_URL=sqlite:////tmp/unused.db \
    python manage.py collectstatic --noinput -v 0 \
 && chown -R wipetrail:wipetrail /app

USER wipetrail
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import sys, urllib.request; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status != 200)"
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["gunicorn", "wipetrail.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "120", "--access-logfile", "-"]

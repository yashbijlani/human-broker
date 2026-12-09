FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install runtime dependencies straight from pyproject.toml so there is one source of truth.
COPY apps/api/pyproject.toml /tmp/pyproject.toml
RUN python - <<'EOF' > /tmp/requirements.txt
import tomllib
data = tomllib.load(open("/tmp/pyproject.toml", "rb"))
print("\n".join(data["project"]["dependencies"]))
EOF
# BuildKit cache mount: dependency wheels persist across image builds on the same
# builder (Render's cache profile permitting) instead of re-downloading every deploy.
RUN --mount=type=cache,target=/root/.cache/pip pip install -r /tmp/requirements.txt

COPY apps/api/app ./app
COPY apps/api/alembic.ini ./alembic.ini
COPY apps/api/migrations ./migrations
COPY apps/api/docker-entrypoint.sh ./docker-entrypoint.sh
RUN chmod +x ./docker-entrypoint.sh \
 && useradd --create-home --uid 10001 --shell /usr/sbin/nologin app \
 && mkdir -p /var/lib/hb/wiki \
 && chown -R app:app /app /var/lib/hb

# A compromised request should not be a root shell in the container.
USER app

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=4s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:' + __import__('os').environ.get('PORT','8000') + '/health', timeout=3).status == 200 else 1)"

# No default args: the entrypoint serves (and optionally migrates) on $PORT.
# The compose `migrate` service overrides the command, which the entrypoint execs directly.
ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD []

FROM python:3.12.16-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 FB_DOCKER=1
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements.txt \
 && python -m pip check \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin flowbridge
COPY api ./api
COPY scripts ./scripts
USER 10001:10001
CMD ["python", "-m", "uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8181", "--no-access-log"]

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    COLLECTOR_DB=/data/collector.db TZ=Europe/Vienna PORT=8080 PUID=99 PGID=100 DC_RUNTIME=docker

WORKDIR /opt/datacollector
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY CHANGELOG.md ./
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh

VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=10s CMD python -m app.healthcheck || exit 1
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]

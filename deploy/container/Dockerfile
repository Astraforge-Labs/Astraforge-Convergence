# Build from the top folder: docker build -f deploy/container/Dockerfile -t astraforge .
FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin astraforge \
 && install -d -o 10001 -g 10001 -m 700 /config /owner /backups /history
WORKDIR /app
COPY requirements-server.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements-server.txt
COPY . .
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 ASTRAFORGE_CONFIG=/config ASTRAFORGE_DATA=/tmp/astraforge
USER 10001
EXPOSE 8080
ENTRYPOINT ["python", "-m", "astraforge"]

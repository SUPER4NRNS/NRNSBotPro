FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libzbar0 fonts-noto-cjk iputils-ping \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --create-home --uid 1000 bot \
    && mkdir -p /app/app/data /app/app/logs /backups \
    && chown -R bot:bot /app /backups

USER bot
CMD ["python", "app/main.py"]

FROM python:3.14-alpine
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY discord/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && adduser -D -u 10001 app
COPY common ./common
COPY discord/app.py .
USER app
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 CMD ["python", "-m", "common.health"]

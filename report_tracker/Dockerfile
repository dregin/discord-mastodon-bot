FROM python:3.14.9-alpine3.24@sha256:dbeb11d16bb95c3a7e3c25c842cb9f20cbc8c18f8be0461a4a0dcc861ad386a0
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY report_tracker/requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt && adduser -D -u 10001 app
COPY common ./common
COPY report_tracker/app.py .
COPY report_tracker/logic.py report_tracker/reminders.py .
USER app
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 CMD ["python", "-m", "common.health"]

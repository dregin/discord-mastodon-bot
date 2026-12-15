FROM python:3.14-alpine
WORKDIR /app
COPY report_tracker/requirements.txt .
RUN pip install -r requirements.txt
COPY common ./common
COPY report_tracker/app.py .
COPY report_tracker/logic.py .

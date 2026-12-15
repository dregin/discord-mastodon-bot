FROM python:3.14-alpine
WORKDIR /app
COPY discord/requirements.txt .
RUN pip install -r requirements.txt
COPY common ./common
COPY discord/app.py .

FROM python:3.14-alpine
WORKDIR /app
COPY mastodon/requirements.txt .
RUN pip install -r requirements.txt
COPY common ./common
COPY mastodon/app.py .

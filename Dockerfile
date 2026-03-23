FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY app /app/app
COPY README.md /app/README.md
COPY docs /app/docs
COPY config-example.py /app/config-example.py
COPY secrets /app/secrets

CMD ["python", "-m", "app.main", "run"]

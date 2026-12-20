FROM python:3.12-slim

WORKDIR /app

COPY App/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --default-timeout=120 --retries=5 -r /tmp/requirements.txt

COPY App /app/App

ENV PYTHONPATH=/app

EXPOSE 8000

CMD ["uvicorn", "App.server:app", "--host", "0.0.0.0", "--port", "8000"]

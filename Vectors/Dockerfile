FROM python:3.12-slim

WORKDIR /app

COPY Vectors/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --default-timeout=120 --retries=5 -r /tmp/requirements.txt

COPY Vectors /app/Vectors

EXPOSE 8004

CMD ["uvicorn", "Vectors.vectors_service:app", "--host", "0.0.0.0", "--port", "8004"]

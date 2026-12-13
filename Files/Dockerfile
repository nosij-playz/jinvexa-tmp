FROM python:3.12-slim

WORKDIR /app

COPY Files/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY Files/files_service.py /app/files_service.py

RUN mkdir -p /data

ENV DATA_ROOT=/data
EXPOSE 8003

CMD ["uvicorn", "files_service:app", "--host", "0.0.0.0", "--port", "8003"]

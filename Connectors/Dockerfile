FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir --default-timeout=60 --retries=5 \
    fastapi "uvicorn[standard]" python-multipart httpx requests ollama pymongo dnspython edge-tts

RUN pip install --no-cache-dir --default-timeout=60 --retries=5 Pillow

RUN pip install --no-cache-dir --default-timeout=60 --retries=5 \
    youtube-transcript-api beautifulsoup4 lxml trafilatura python-docx readability-lxml markdownify

RUN pip install --no-cache-dir --default-timeout=60 --retries=5 "PyMuPDF<2"

RUN pip install --no-cache-dir --default-timeout=60 --retries=5 playwright \
    && apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir --default-timeout=60 --retries=5 psycopg2-binary

RUN pip install --no-cache-dir --default-timeout=120 --retries=5 \
    google-api-python-client google-auth-oauthlib google-auth-httplib2 google-auth

COPY Connectors /app/Connectors

ENV PYTHONPATH=/app

EXPOSE 8002

CMD ["uvicorn", "Connectors.connectors:app", "--host", "0.0.0.0", "--port", "8002"]

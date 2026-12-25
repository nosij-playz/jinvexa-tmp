FROM python:3.12-slim

WORKDIR /app

COPY App/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --default-timeout=120 --retries=5 -r /tmp/requirements.txt

COPY App /app/App
RUN sed -i 's/\r$//' /app/App/entrypoint.sh && chmod +x /app/App/entrypoint.sh

ENV PYTHONPATH=/app

EXPOSE 8000

CMD ["/app/App/entrypoint.sh"]

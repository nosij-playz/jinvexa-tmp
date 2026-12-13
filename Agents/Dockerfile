FROM python:3.12-slim

WORKDIR /app

COPY Agents/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --default-timeout=120 --retries=5 -r /tmp/requirements.txt

COPY Agents /app/Agents

ENV PYTHONPATH=/app

EXPOSE 8001

CMD ["uvicorn", "Agents.agents:app", "--host", "0.0.0.0", "--port", "8001"]

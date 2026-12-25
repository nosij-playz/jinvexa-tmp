#!/bin/sh
set -eu

# Run the ARQ course-generation worker and the FastAPI server together inside `app`
# so no separate course-worker container is needed.
arq App.jinvexa.course_worker.WorkerSettings &
WORKER_PID=$!

uvicorn App.server:app --host 0.0.0.0 --port 8000 &
API_PID=$!

cleanup() {
  kill "$API_PID" "$WORKER_PID" 2>/dev/null || true
  wait "$API_PID" "$WORKER_PID" 2>/dev/null || true
}
trap cleanup TERM INT

while kill -0 "$API_PID" 2>/dev/null && kill -0 "$WORKER_PID" 2>/dev/null; do
  sleep 2
done

cleanup
exit 1

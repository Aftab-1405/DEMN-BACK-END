#!/bin/bash
# Render Free Tier Optimized Start Script
# Runs minimal processes to stay within 512MB memory limit

echo "Starting DEMN Backend (Memory-Optimized for Render Free Tier)..."

set -e

# Validate required env vars
for var in SECRET_KEY JWT_SECRET_KEY REDIS_URL DATABASE_URL; do
    if [ -z "${!var}" ]; then
        echo "ERROR: $var environment variable is required"
        exit 1
    fi
done
echo "Environment variables validated ✓"

# Test connections
echo "Testing Redis connection..."
python -c "import redis; import os; r = redis.from_url(os.environ['REDIS_URL']); r.ping(); print('Redis connected ✓')"

echo "Testing Database connection..."
python -c "from sqlalchemy import create_engine; import os; engine = create_engine(os.environ['DATABASE_URL'].replace('postgres://', 'postgresql://', 1) if os.environ['DATABASE_URL'].startswith('postgres://') else os.environ['DATABASE_URL']); engine.connect(); print('Database connected ✓')"

# --- MEMORY-OPTIMIZED: Single Celery worker with both queues ---
# Combines fact_checking and maintenance queues in one worker
# Uses solo pool (no extra processes) to minimize memory
echo "Starting Celery Worker (combined queues, memory-optimized)..."
celery -A celery_app worker \
    -Q fact_checking,maintenance \
    -n worker@%h \
    --pool solo \
    --loglevel WARNING &
WORKER_PID=$!
echo "Celery worker started with PID: $WORKER_PID"

# --- Celery Beat with minimal memory ---
echo "Starting Celery Beat (scheduler)..."
celery -A celery_app beat --loglevel WARNING &
BEAT_PID=$!
echo "Celery Beat started with PID: $BEAT_PID"

# Cleanup function
cleanup() {
    echo "Shutting down services..."
    kill $WORKER_PID $BEAT_PID 2>/dev/null || true
    wait
    echo "All services stopped"
}
trap cleanup EXIT INT TERM

sleep 2

# --- Gunicorn with minimal workers ---
# 1 worker with 2 threads = ~100MB RAM usage for Flask
echo "Starting Gunicorn (Flask app, memory-optimized)..."
exec gunicorn \
    --bind 0.0.0.0:$PORT \
    --workers 1 \
    --threads 2 \
    --timeout 120 \
    --worker-class gthread \
    --access-logfile - \
    --error-logfile - \
    --log-level warning \
    "run:app"

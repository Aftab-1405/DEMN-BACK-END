#!/bin/bash
# Render Deployment Start Script
# This script starts all required services in a single container (free tier compatible)

echo "Starting DEMN Backend Services..."

# Exit on any error
set -e

# Check required environment variables
if [ -z "$SECRET_KEY" ]; then
    echo "ERROR: SECRET_KEY environment variable is required"
    exit 1
fi

if [ -z "$JWT_SECRET_KEY" ]; then
    echo "ERROR: JWT_SECRET_KEY environment variable is required"
    exit 1
fi

if [ -z "$REDIS_URL" ]; then
    echo "ERROR: REDIS_URL environment variable is required"
    exit 1
fi

if [ -z "$DATABASE_URL" ]; then
    echo "ERROR: DATABASE_URL environment variable is required"
    exit 1
fi

echo "Environment variables validated ✓"

# Test Redis connection
echo "Testing Redis connection..."
python -c "import redis; import os; r = redis.from_url(os.environ['REDIS_URL']); r.ping(); print('Redis connected ✓')"

# Test Database connection
echo "Testing Database connection..."
python -c "from sqlalchemy import create_engine; import os; engine = create_engine(os.environ['DATABASE_URL']); engine.connect(); print('Database connected ✓')"

# Start Celery Beat in background (periodic tasks)
echo "Starting Celery Beat (scheduler)..."
celery -A celery_app beat --loglevel INFO &
BEAT_PID=$!
echo "Celery Beat started with PID: $BEAT_PID"

# Start Celery Worker for fact_checking queue
echo "Starting Celery Worker (fact_checking queue)..."
celery -A celery_app worker -Q fact_checking -n fact_worker@%h --pool threads --concurrency 4 --loglevel INFO &
FACT_WORKER_PID=$!
echo "Fact checking worker started with PID: $FACT_WORKER_PID"

# Start Celery Worker for maintenance queue
echo "Starting Celery Worker (maintenance queue)..."
celery -A celery_app worker -Q maintenance -n maintenance_worker@%h --pool threads --concurrency 2 --loglevel INFO &
MAINT_WORKER_PID=$!
echo "Maintenance worker started with PID: $MAINT_WORKER_PID"

# Function to cleanup background processes on exit
cleanup() {
    echo "Shutting down services..."
    kill $BEAT_PID $FACT_WORKER_PID $MAINT_WORKER_PID 2>/dev/null || true
    wait
    echo "All services stopped"
}

# Register cleanup function
trap cleanup EXIT INT TERM

# Wait a bit for workers to start
sleep 3

# Start Gunicorn (Flask app) in foreground
echo "Starting Gunicorn (Flask app)..."
exec gunicorn \
    --bind 0.0.0.0:$PORT \
    --workers 2 \
    --threads 4 \
    --timeout 120 \
    --access-logfile - \
    --error-logfile - \
    --log-level info \
    "run:app"

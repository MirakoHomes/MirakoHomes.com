#!/bin/bash
set -e

# Function to wait for PostgreSQL
wait_for_postgres() {
    echo "Waiting for PostgreSQL..."
    while ! python -c "
import os
import psycopg
conn = psycopg.connect(
    host=os.environ.get('DB_HOST', 'db'),
    port=os.environ.get('DB_PORT', '5432'),
    user=os.environ.get('DB_USER', 'postgres'),
    password=os.environ.get('DB_PASS', ''),
    dbname=os.environ.get('DB_NAME', 'mirakohomes'),
    connect_timeout=5
)
conn.close()
" 2>/dev/null; do
        echo "PostgreSQL is unavailable - sleeping"
        sleep 2
    done
    echo "PostgreSQL is up!"
}

# Function to wait for Redis
wait_for_redis() {
    echo "Waiting for Redis..."
    while ! python -c "
import redis
import os
r = redis.from_url(os.environ.get('CELERY_BROKER_URL', 'redis://redis:6379/0'))
r.ping()
" 2>/dev/null; do
        echo "Redis is unavailable - sleeping"
        sleep 2
    done
    echo "Redis is up!"
}

# Main execution
case "$1" in
    web)
        wait_for_postgres

        echo "Running database migrations..."
        python manage.py migrate --noinput

        echo "Collecting static files..."
        python manage.py collectstatic --noinput

        echo "Compressing static files..."
        python manage.py compress --force || true

        echo "Starting Gunicorn..."
        exec gunicorn website.wsgi:application \
            --bind 0.0.0.0:8000 \
            --workers 4 \
            --timeout 120 \
            --access-logfile - \
            --error-logfile -
        ;;
    celery-worker)
        wait_for_postgres
        wait_for_redis

        echo "Starting Celery worker..."
        exec celery -A web.celery worker \
            --loglevel=info \
            --concurrency=2
        ;;
    celery-beat)
        wait_for_postgres
        wait_for_redis

        echo "Starting Celery beat..."
        exec celery -A web.celery beat \
            --loglevel=info
        ;;
    *)
        exec "$@"
        ;;
esac

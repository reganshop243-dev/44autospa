# Online server (Railway builds this automatically when it finds a Dockerfile).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt requirements-cloud.txt ./
RUN pip install --no-cache-dir -r requirements-cloud.txt

COPY . .
# Collect the CSS/JS/icons once at build time (a throw-away key is enough for this step).
RUN SPA_SECRET_KEY=build-time-only-not-used-at-runtime python manage.py collectstatic --noinput

# On every start: update the database tables, then serve. Railway provides $PORT.
CMD ["sh", "-c", "python manage.py migrate --noinput && exec gunicorn config.wsgi --bind 0.0.0.0:${PORT:-8000} --workers 2 --threads 4 --timeout 60 --access-logfile -"]

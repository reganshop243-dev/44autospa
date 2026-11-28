
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt requirements-cloud.txt ./

RUN pip install --no-cache-dir -r requirements-cloud.txt

COPY . .

RUN SPA_SECRET_KEY=build-time-only-not-used-at-runtime python manage.py collectstatic --noinput

CMD ["sh", "-c", "exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers 2 --threads 4 --timeout 60 --access-logfile -"]

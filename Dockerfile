FROM python:3.12-slim

# System deps (libpq for psycopg)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install pipenv (pinning avoids random CLI behavior changes)
RUN pip install --no-cache-dir "pipenv==2024.4.1"

COPY Pipfile Pipfile.lock /app/

# Strictly install from Pipfile.lock into the system environment
# --deploy: fail if lock can't be satisfied
# --ignore-pipfile: ignore Pipfile and trust the lock
RUN pipenv install --system --deploy --ignore-pipfile

# Copy the rest of the source
COPY . /app

EXPOSE 80

CMD ["gunicorn", "--config", "gunicorn_config.py", "src.main:app"]
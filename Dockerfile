FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.lock ./
RUN python -m pip install --no-cache-dir -r requirements.lock

COPY pyproject.toml ./
COPY src ./src
RUN python -m pip install --no-cache-dir --no-deps . \
    && groupadd --system app \
    && useradd --system --gid app --no-create-home app \
    && mkdir /data \
    && chown app:app /data

USER app
ENV INCIDENT_DB_PATH=/data/incidents.sqlite3
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "incident_response.api:app", "--host", "0.0.0.0", "--port", "8000"]

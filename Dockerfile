FROM python:3.11-slim

WORKDIR /app

# psycopg2-binary ships precompiled wheels, so no apt-get for libpq-dev/gcc needed.
COPY pyproject.toml .
COPY src/ src/
RUN pip install --no-cache-dir .

EXPOSE 8000

CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY politrader ./politrader
COPY schema.sql ./schema.sql
COPY data/politrader.db ./data/politrader.db
RUN pip install --no-cache-dir -e .
EXPOSE 8000
CMD ["uvicorn", "politrader.app.main:app", "--host", "0.0.0.0", "--port", "8000"]

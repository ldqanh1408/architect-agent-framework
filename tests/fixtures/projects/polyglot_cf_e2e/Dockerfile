FROM python:3.12-slim AS builder
WORKDIR /app
COPY backend/requirements.txt .

FROM python:3.12-slim
WORKDIR /app
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "backend.app:app"]

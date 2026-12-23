# Multi-stage build fixture for Stage 0 and Stage 1 Dockerfile parsing
FROM python:3.12-slim AS builder
WORKDIR /app
RUN pip install --no-cache-dir .

FROM alpine:3.20
COPY --from=builder /app /app
EXPOSE 8080 8443/tcp

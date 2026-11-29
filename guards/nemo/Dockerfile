FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "fastapi>=0.115" "uvicorn>=0.30" "httpx>=0.27" "nemoguardrails>=0.25.0" "openai>=1.50"
COPY app.py .
COPY rails rails
ENV PYTHONUNBUFFERED=1 GUARD_RAILS_DIR=/app/rails OPENAI_API_KEY=not-used-the-egress-has-no-auth
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]

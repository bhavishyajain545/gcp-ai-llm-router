FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends gcc g++ && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && python -m spacy download en_core_web_lg \
 && apt-get purge -y gcc g++ && apt-get autoremove -y
COPY app.py .
COPY rails rails
ENV PYTHONUNBUFFERED=1 GUARD_RAILS_DIR=/app/rails OPENAI_API_KEY=not-used-the-egress-has-no-auth
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--timeout-keep-alive", "30"]

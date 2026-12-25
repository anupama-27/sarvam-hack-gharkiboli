FROM python:3.12-slim

# Hugging Face Spaces runs containers as user 1000; Render and Railway are fine with it too.
RUN useradd -m -u 1000 app && mkdir -p /data && chown app /data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=app . .
USER app

ENV DATA_DIR=/data PORT=7860
EXPOSE 7860
CMD uvicorn backend.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips="*"

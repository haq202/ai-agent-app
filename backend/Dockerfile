FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/models

RUN useradd -m -u 1000 app \
    && mkdir -p /app /data/uploads /models \
    && chown -R app:app /app /data /models

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=app:app app ./app

USER app
EXPOSE 8000
# --proxy-headers: tin X-Forwarded-Proto từ nginx để cookie biết đang chạy HTTPS qua tunnel.
# Backend chỉ có nginx và máy local truy cập được nên cho phép mọi nguồn chuyển tiếp.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
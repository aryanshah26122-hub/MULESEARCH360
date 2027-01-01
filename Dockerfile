FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY backend/ ./backend/
COPY config/ ./config/
COPY data_v2/ ./data_v2/
COPY models/ ./models/
COPY exports/temporal_cycles_15m.json ./exports/temporal_cycles_15m.json
COPY benchmarks/paysim/results.json ./benchmarks/paysim/results.json
ARG TRUSTED_FREEZE_SHA256
RUN test -n "$TRUSTED_FREEZE_SHA256" \
    && printf '%s  models/freeze.json\n' "$TRUSTED_FREEZE_SHA256" | sha256sum -c - \
    && python -c "from backend.verify_integrity import verify; print(verify())"
USER 65534:65534
EXPOSE 10000
CMD ["sh", "-c", "exec python -m uvicorn backend.app:app --host 0.0.0.0 --port ${PORT:-10000}"]

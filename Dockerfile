FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py . 
COPY *.json . 2>/dev/null || true
COPY update_offset.txt . 2>/dev/null || true

CMD ["python", "worker.py"]

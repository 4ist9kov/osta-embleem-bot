FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py worker.py web_server.py ./
COPY webapp ./webapp
COPY seen.json items.json sellers.json user_state.json update_offset.txt ./

CMD ["python", "worker.py"]

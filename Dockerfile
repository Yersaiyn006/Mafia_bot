FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Render/Railway/Fly задают PORT сами; по умолчанию 10000 (как в main.py)
EXPOSE 10000

CMD ["python", "main.py"]

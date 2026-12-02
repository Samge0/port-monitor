FROM python:3.12-slim

WORKDIR /srv

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY static ./static

RUN mkdir -p /srv/data

EXPOSE 8850

CMD ["python", "-m", "uvicorn", "app.web:app", "--host", "0.0.0.0", "--port", "8850"]

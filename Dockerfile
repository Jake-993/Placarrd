FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends libcairo2 tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY fonts ./fonts

# what this image was built from, for Settings → Updates (set by the GitHub workflow)
ARG PLACARRD_COMMIT=""
ARG PLACARRD_BUILT=""
ARG PLACARRD_CHANNEL=""
ENV PLACARRD_COMMIT=$PLACARRD_COMMIT \
    PLACARRD_BUILT=$PLACARRD_BUILT \
    PLACARRD_CHANNEL=$PLACARRD_CHANNEL

ENV PLACARRD_DATA=/data \
    PYTHONUNBUFFERED=1 \
    TZ=UTC
VOLUME /data
EXPOSE 7272

HEALTHCHECK --interval=60s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7272/api/meta')" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7272"]

FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    git \
    libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt /app/requirements.txt

RUN pip install --no-cache-dir -r requirements.txt

RUN git clone --depth 1 https://github.com/gokhaneraslan/chatterbox-finetuning.git /opt/chatterbox-finetuning \
    && cd /opt/chatterbox-finetuning \
    && python setup.py

COPY . /app

ENV TRANSFORMERS_CACHE=/root/.cache/huggingface
ENV CHATTERBOX_FINETUNING_DIR=/opt/chatterbox-finetuning
ENV CHATTERBOX_BASE_MODEL_DIR=/opt/chatterbox-finetuning/pretrained_models
ENV SAUTI_TTS_MODEL_ID=msingiai/sauti_tts_v2
EXPOSE 8002

HEALTHCHECK --interval=30s --timeout=10s --retries=3 --start-period=120s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8002/health')"

CMD ["python", "server.py"]

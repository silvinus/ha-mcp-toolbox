ARG BUILD_FROM
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core iputils-ping openssh-client tzdata && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir aiohttp==3.14.5 paho-mqtt==2.2.0 numpy==2.2.6 pillow==13.0.0 onnxruntime==1.23.2 "tokenizers<1"
COPY app/ /app/
CMD ["python3", "-u", "/app/server.py"]

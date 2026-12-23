ARG BUILD_FROM
FROM python:3.12-slim
RUN pip install --no-cache-dir aiohttp==3.14.5
COPY app/ /app/
CMD ["python3", "-u", "/app/server.py"]

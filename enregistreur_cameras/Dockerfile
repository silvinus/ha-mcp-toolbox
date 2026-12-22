ARG BUILD_FROM
FROM alpine:3.22
RUN apk add --no-cache ffmpeg python3 py3-aiohttp tzdata
COPY app/ /app/
CMD ["python3", "-u", "/app/server.py"]

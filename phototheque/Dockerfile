ARG BUILD_FROM
FROM alpine:3.22
RUN apk add --no-cache python3 py3-aiohttp py3-paho-mqtt openssh-client-default tzdata
COPY app/ /app/
CMD ["python3", "-u", "/app/server.py"]

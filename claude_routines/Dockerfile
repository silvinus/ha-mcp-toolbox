ARG BUILD_FROM
FROM node:22-bookworm-slim

ARG CLAUDE_CODE_VERSION=2.1.336
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl jq tzdata bash git \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && npm cache clean --force

COPY rootfs/ /
RUN chmod +x /usr/local/bin/ha /usr/local/bin/claude-routines-run

CMD ["/usr/local/bin/claude-routines-run"]

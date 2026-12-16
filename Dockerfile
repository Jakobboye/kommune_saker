ARG BUILD_FROM=python:3.12-slim
FROM ${BUILD_FROM}

WORKDIR /opt/kommune-saker

RUN if command -v apk >/dev/null 2>&1; then \
      apk add --no-cache python3 python3-dev py3-pip gcc musl-dev \
        libffi-dev libxml2-dev libxslt-dev; \
    fi

COPY pyproject.toml ./
COPY app ./app
COPY run.sh /run.sh

RUN python3 -m pip install --no-cache-dir --break-system-packages .
RUN chmod +x /run.sh

ENV KOMMUNE_SAKER_DATA_DIR=/data
ENV PYTHONUNBUFFERED=1

EXPOSE 8000
VOLUME ["/data"]

CMD ["/run.sh"]


FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 COMPANION_DATA_DIR=/data
WORKDIR /srv/app
# Editable install: the source stays in /srv/app, so companion/static and data/ (looked up as ../data) are in place.
COPY app/pyproject.toml ./
COPY app/companion ./companion
COPY app/data ./data
RUN pip install -e . && useradd --system --uid 10001 --no-create-home companion && mkdir /data && chown companion /data
USER companion
VOLUME /data
EXPOSE 8090
# Single worker: locks and sessions are in-process. X-Forwarded-Proto from the reverse proxy decides the cookie Secure flag.
CMD ["uvicorn", "companion.web:app", "--host", "0.0.0.0", "--port", "8090", "--proxy-headers", "--forwarded-allow-ips=*"]

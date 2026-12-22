FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 COMPANION_DATA_DIR=/data
WORKDIR /srv/app
# Editable install: zdroj zůstane v /srv/app, takže companion/static i data/ (hledá se jako ../data) jsou na svém místě.
COPY app/pyproject.toml ./
COPY app/companion ./companion
COPY app/data ./data
RUN pip install -e . && useradd --system --uid 10001 --no-create-home companion && mkdir /data && chown companion /data
USER companion
VOLUME /data
EXPOSE 8090
# Jediný worker: zámky a session jsou v procesu. X-Forwarded-Proto z reverzní proxy určuje příznak Secure u cookie.
CMD ["uvicorn", "companion.web:app", "--host", "0.0.0.0", "--port", "8090", "--proxy-headers", "--forwarded-allow-ips=*"]

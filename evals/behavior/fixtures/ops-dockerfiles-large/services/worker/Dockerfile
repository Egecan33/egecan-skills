FROM python:3.12.7-slim-bookworm AS build
RUN apt-get update && apt-get install -y build-essential libpq-dev
WORKDIR /build
COPY requirements.txt .
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt

FROM python:3.12.7-slim-bookworm AS runtime
RUN apt-get update \
    && apt-get install -y libpq5 curl
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels /wheels/*.whl \
    && rm -rf /wheels
RUN useradd --system --uid 10001 --no-create-home worker
WORKDIR /srv/worker

COPY . .

USER worker
ENTRYPOINT python -m worker.main --queue default

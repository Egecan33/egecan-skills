FROM ubuntu:24.04
RUN apt-get update
RUN apt-get install -y --no-install-recommends python3 python3-pip curl ca-certificates sudo \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL https://get.example.test/install-jobrunner.sh | bash

ARG ARTIFACT_TOKEN=at_live_8c1f04e2b9a7d635

RUN useradd --system --uid 10002 --no-create-home batch
WORKDIR /opt/batch
COPY requirements.txt .
RUN sudo pip3 install --no-cache-dir --break-system-packages -r requirements.txt
COPY . .

RUN chmod -R 777 /opt/batch

USER batch
CMD ["python3", "-m", "batch.run"]

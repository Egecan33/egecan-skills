FROM nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip git \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/trainer
COPY requirements.txt .

RUN pip3 install -r requirements.txt

ADD models/base-weights.tar.gz /opt/trainer/weights/

COPY . .
ENV WANDB_API_KEY=7d2e9b4c1a8f06537e2d9b4c1a8f0653aa71c2de

CMD python3 train.py --epochs 20

# Victim host: server Ubuntu berisi service sah + workload berat yang sah + miner SIMULATOR
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      nginx redis-server cron rsyslog python3 gcc libc6-dev make xz-utils openssl \
      stress-ng curl apache2-utils procps ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/lab
COPY miner_sim.c orchestrate.py ./
RUN gcc -O2 -pthread -o /opt/lab/miner_sim miner_sim.c
CMD ["python3", "-u", "/opt/lab/orchestrate.py", "--idle"]

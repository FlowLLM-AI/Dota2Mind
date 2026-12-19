FROM ubuntu:22.04
ARG RUN_UID=1000
ARG APT_MIRROR
RUN if [ -n "$APT_MIRROR" ]; then \
      sed -i -E "s@http://(archive.ubuntu.com|security.ubuntu.com)/ubuntu@$APT_MIRROR@g" /etc/apt/sources.list; \
    fi \
 && apt-get -o Acquire::Retries=2 update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl lib32gcc-s1 lib32stdc++6 procps python3 lua5.2 lua5.1 lua-socket \
    libx11-6 libdrm2 libva2 libvdpau1 libharfbuzz0b libfribidi0 libglib2.0-0 libthai0 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --no-log-init -u "${RUN_UID}" -g 100 -d /home/dota -M dota
ENV HOME=/home/dota
USER dota
WORKDIR /home/dota

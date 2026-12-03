# The browser and its private trust store exist only in the owned test container.
FROM mcr.microsoft.com/playwright/python:v1.64.1-noble
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    avahi-daemon avahi-utils dbus python3-dbus libnss-mdns libnss3-tools curl openssl iproute2 util-linux \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir playwright==1.64.1
# Flat .local names use the ordinary libc mDNS resolver, including in Chromium.
RUN sed -i 's/^hosts:.*/hosts: files mdns4_minimal [NOTFOUND=return] dns/' /etc/nsswitch.conf
CMD ["sleep", "infinity"]

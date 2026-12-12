FROM debian:trixie-slim
RUN apt-get update -qq && apt-get install -y --no-install-recommends python3 age && rm -rf /var/lib/apt/lists/*
ENTRYPOINT ["python3", "/scenario.py"]

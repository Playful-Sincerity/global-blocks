FROM debian:bookworm-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends fuse python3-fusepy \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY portable/ /app/portable/
CMD ["python3", "-m", "portable.linux.smoke"]

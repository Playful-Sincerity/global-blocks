FROM debian:bookworm-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ed fuse python3-fusepy \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY portable/ /app/portable/
COPY plugins/global-blocks/filesystem/snapshot.py /app/plugins/global-blocks/filesystem/snapshot.py
COPY plugins/global-blocks/hooks-handlers/portal_syntax.py /app/plugins/global-blocks/hooks-handlers/portal_syntax.py
CMD ["python3", "-m", "portable.linux.smoke"]

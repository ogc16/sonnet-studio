# Sonnet Studio — local procedural + SD stills video renderer.
# Build: docker build -t sonnet-studio .
# Run:   docker run --rm -v "$PWD/output:/app/output" sonnet-studio --quick --idea "neon sunrise"
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN pip install --no-cache-dir numpy pillow imageio-ffmpeg

COPY studio/ ./studio/
COPY plans/ ./plans/
COPY README.md LICENSE ./

RUN useradd --create-home --uid 10001 sonnet \
    && mkdir -p /app/output \
    && chown -R sonnet:sonnet /app

USER sonnet
VOLUME ["/app/output"]

ENTRYPOINT ["python", "studio/make_video.py"]
CMD ["--doctor"]

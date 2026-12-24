FROM python:3.12.8-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

WORKDIR /srv

# No third-party packages yet. When httpx and the control server are added,
# add a pinned requirements.txt and install it here.
COPY main.py .

# Run as a non-root user
RUN useradd --system --no-create-home sim
USER sim

CMD ["python", "main.py"]

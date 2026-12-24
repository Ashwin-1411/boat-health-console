FROM python:3.12.8-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py model.py sender.py faults.py control.py ./

# Run as a non-root user
RUN useradd --system --no-create-home sim
USER sim

# Control server port. Not published: only the compose network can reach it.
EXPOSE 9000

CMD ["python", "main.py"]

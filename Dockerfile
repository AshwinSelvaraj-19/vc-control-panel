FROM python:3.12-slim

WORKDIR /app

# No build tools needed: all dependencies ship wheels.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Local SQLite data lives here (settings fallback, presets, stats).
VOLUME ["/app/data"]

# The bot connects outbound to Discord; it serves no HTTP port.
CMD ["python", "main.py"]

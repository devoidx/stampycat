FROM python:3.12-slim
WORKDIR /app
# DejaVu fonts for the PDF album (covers ½, £ and accented names); glib for OpenCV
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core libglib2.0-0 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app
RUN mkdir -p /data/media
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

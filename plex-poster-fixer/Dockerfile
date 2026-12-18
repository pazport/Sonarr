FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY plex_poster_fixer.py .

RUN useradd --create-home --uid 1000 fixer
USER fixer

ENTRYPOINT ["python", "/app/plex_poster_fixer.py"]

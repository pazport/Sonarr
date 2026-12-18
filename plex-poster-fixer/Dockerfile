FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    CONFIG_DIR=/config \
    WEB_PORT=8484

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY plex_poster_fixer.py webapp.py ./
COPY static ./static

RUN useradd --create-home --uid 1000 fixer \
 && mkdir -p /config && chown fixer:fixer /config
USER fixer

VOLUME /config
EXPOSE 8484

# Web UI by default. For the command-line version run:
#   docker run --rm --entrypoint python plex-poster-fixer plex_poster_fixer.py --help
ENTRYPOINT ["python", "/app/webapp.py"]

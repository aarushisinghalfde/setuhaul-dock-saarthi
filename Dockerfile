FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
# Presidio's spaCy model is large and the local demo runs with PRESIDIO_ENABLED=0 (our regex recognizers stay on).
ARG WITH_PRESIDIO=0
RUN pip install --no-cache-dir -r requirements.txt && \
    if [ "$WITH_PRESIDIO" = "1" ]; then python -m spacy download en_core_web_sm; fi
COPY . .
EXPOSE 8000

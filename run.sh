#!/usr/bin/with-contenv bashio

export KOMMUNE_SAKER_DATA_DIR=/data
export KOMMUNE_SAKER_OLLAMA_BASE_URL="$(bashio::config 'ollama_url')"
export KOMMUNE_SAKER_OLLAMA_MODEL="$(bashio::config 'model')"

exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000


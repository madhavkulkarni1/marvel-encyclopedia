#!/usr/bin/env bash
set -euo pipefail

OLLAMA_URL="${OLLAMA_BASE_URL:-http://localhost:11434}"

echo "Checking Ollama at ${OLLAMA_URL}..."
curl -fsS "${OLLAMA_URL}/api/tags" > /dev/null

echo "Pulling nomic-embed-text..."
curl -fsS "${OLLAMA_URL}/api/pull" -d '{"name":"nomic-embed-text"}' | tail -n 5

echo "Pulling qwen3.5:4b..."
curl -fsS "${OLLAMA_URL}/api/pull" -d '{"name":"qwen3.5:4b"}' | tail -n 5

echo "Verifying embedding dimension..."
DIM=$(curl -fsS "${OLLAMA_URL}/api/embeddings" \
  -d '{"model":"nomic-embed-text","prompt":"search_query: Captain America 1944"}' \
  | python3 -c "import sys,json; print(len(json.load(sys.stdin)['embedding']))")
echo "nomic-embed-text embedding dim = ${DIM}"

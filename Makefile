.PHONY: lint test build up down logs init-stores ingest smoke

lint:
	ruff check --config app/pyproject.toml app tests
	mypy --config-file app/pyproject.toml app

test:
	pytest -c app/pyproject.toml -v

build:
	docker build --target api -t marvel-rag-api:dev -f app/Dockerfile .
	docker build --target ingestor -t marvel-rag-ingestor:dev -f app/Dockerfile .

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f rag-api rag-ingestor

init-stores:
	python scripts/init_stores.py

ingest:
	python -m app.ingest.producer

smoke:
	python scripts/smoke_test.py

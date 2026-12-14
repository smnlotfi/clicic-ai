.PHONY: up down build logs test seed lint audit lock

up:
	docker compose up --build

down:
	docker compose down

build:
	docker compose build

logs:
	docker compose logs -f

lock:
	cd backend && uv lock

test:
	docker compose run --rm backend pytest -v

seed:
	docker compose run --rm backend python -m scripts.seed

lint:
	docker compose run --rm backend ruff check app tests scripts

audit:
	docker compose run --rm backend pip-audit
	docker compose run --rm frontend npm audit

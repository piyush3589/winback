.PHONY: install install-dev lint format typecheck test eval run api docker-up docker-down clean

install:
	pip install -r requirements.txt

install-dev:
	pip install -r requirements.txt -r requirements-dev.txt

lint:
	ruff check .

format:
	black . && ruff check --fix .

typecheck:
	mypy winback

test:
	pytest -q

eval:
	python -m evals.run_evals

run:
	python run.py --reset

api:
	uvicorn winback.api:app --reload

docker-up:
	docker compose up --build

docker-down:
	docker compose down -v

clean:
	rm -rf .pytest_cache data/winback.db
	find . -type d -name __pycache__ -exec rm -rf {} +

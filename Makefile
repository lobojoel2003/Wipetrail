# Common tasks. Run `make help` for the list.
PYTHON ?= python3
VENV ?= .venv
BIN := $(VENV)/bin
VERSION := $(shell $(PYTHON) -c "import re,pathlib;print(re.search(r'__version__ = \"(.+?)\"', pathlib.Path('wipetrail/__init__.py').read_text()).group(1))")

.PHONY: help install test lint format check migrate demo run docker build agent-bundle release-notes clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

install: ## Create a virtualenv with development dependencies
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install -r requirements-dev.txt
	$(BIN)/pip install -e . --no-deps

test: ## Run the test suite with coverage (needs PostgreSQL, see DATABASE_URL)
	$(BIN)/pytest --cov --cov-report=term

lint: ## Lint Python and shell code
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .
	$(BIN)/shellcheck -s sh agent/wipetrail-agent agent/shredos/build-image.sh \
	  agent/shredos/overlay/etc/init.d/S99wipetrail docker/entrypoint.sh scripts/package-agent.sh

format: ## Format Python code
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .

check: lint test ## Lint and test

migrate: ## Apply database migrations
	DJANGO_DEBUG=true $(BIN)/python manage.py migrate

demo: migrate ## Load demo data (users: coordinator / technician, password wipetrail-demo)
	DJANGO_DEBUG=true $(BIN)/python manage.py wipetrail_demo

run: ## Run the development server on :8000
	DJANGO_DEBUG=true $(BIN)/python manage.py runserver 0.0.0.0:8000

docker: ## Build the Docker image tagged with the current version
	docker build --build-arg WIPETRAIL_VERSION=$(VERSION) \
	  --build-arg WIPETRAIL_GIT_SHA=$$(git rev-parse HEAD) \
	  --build-arg WIPETRAIL_BUILD_DATE=$$(date -u +%Y-%m-%dT%H:%M:%SZ) \
	  -t wipetrail:$(VERSION) -t wipetrail:latest .

build: ## Build the Python sdist and wheel into dist/
	$(BIN)/python -m build

agent-bundle: ## Package the ShredOS agent into dist/
	sh scripts/package-agent.sh $(VERSION)

release-notes: ## Print the CHANGELOG section for the current version
	$(BIN)/python scripts/changelog.py $(VERSION)

clean: ## Remove build output
	rm -rf build dist wipetrail.egg-info staticfiles .pytest_cache .ruff_cache .coverage htmlcov

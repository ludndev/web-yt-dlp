.DEFAULT_GOAL := help

COMPOSE := docker compose

.PHONY: help
help: ## Show this help
	@echo "Available commands:"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

.env: ## Create .env from .env.example if it doesn't exist yet
	@test -f .env || cp .env.example .env

.PHONY: build
build: .env ## Build all Docker images
	$(COMPOSE) build

.PHONY: up
up: .env ## Start the full stack (redis, rustfs, backend, worker, frontend, nginx) in the background
	$(COMPOSE) up -d --build
	@echo "App:      http://localhost:8080"
	@echo "API docs: http://localhost:8080/api/docs"
	@echo "RustFS console: http://localhost:9001 (rustfsadmin/rustfsadmin by default)"

.PHONY: down
down: ## Stop and remove all containers
	$(COMPOSE) down

.PHONY: logs
logs: ## Follow logs for all services
	$(COMPOSE) logs -f

.PHONY: restart
restart: down up ## Restart the full stack

.PHONY: test
test: ## Run backend tests
	cd backend && pip install -q -r requirements-dev.txt && python -m pytest -v

.PHONY: lint
lint: ## Lint backend (ruff) and frontend (next lint)
	cd backend && pip install -q ruff && ruff check .
	cd frontend && npm install --no-audit --no-fund && npm run lint

.PHONY: clean
clean: ## Remove containers, volumes, and local build artifacts
	$(COMPOSE) down -v
	rm -rf backend/__pycache__ backend/.pytest_cache backend/app/__pycache__ backend/tests/__pycache__
	rm -rf frontend/.next frontend/node_modules

.PHONY: shell-backend
shell-backend: ## Open a shell in the backend container
	$(COMPOSE) exec backend /bin/bash

.PHONY: shell-worker
shell-worker: ## Open a shell in the worker container
	$(COMPOSE) exec worker /bin/bash

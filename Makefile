.PHONY: help install clean test lint format check-types check run-jupyterlab db-init db-reset kaggle-load setup dw-load dashboard open-dashboard serve-dashboard pipeline-local pipeline-client pipeline-all quality lock lock-check lock-upgrade pre-commit airflow-up airflow-down airflow-logs airflow-smoke

help:
	@echo "📊 Insurance Analytics"
	@echo ""
	@echo "Available commands:"
	@echo "  make install        - Install all dependencies"
	@echo "  make lock           - Update requirements-lock.txt after changing a requirements file"
	@echo "  make lock-upgrade   - Move every locked package to its newest allowed version"
	@echo "  make clean          - Clean build artifacts and cache"
	@echo "  make test           - Run tests with coverage"
	@echo "  make lint           - Run linters (ruff, pylint)"
	@echo "  make format         - Format code (ruff format + ruff check --fix)"
	@echo "  make check-types    - Run type checking (mypy)"
	@echo "  make quality        - Run code quality checks (bandit, radon)"
	@echo "  make pre-commit     - Run pre-commit hooks"
	@echo "  make check          - Run all checks (lint, type, test, quality)"
	@echo "  make run-jupyterlab - Start JupyterLab"
	@echo "  make db-init        - Initialize database"
	@echo "  make db-reset       - Reset database"
	@echo "  make kaggle-load    - Load Kaggle dataset into database (first download needs Kaggle credentials)"
	@echo "  make setup          - Full setup (db + kaggle data)"
	@echo "  make dw-load            - Load DuckDB data warehouse (outputs/insurance_dw.duckdb)"
	@echo "  make dashboard          - Generate interactive HTML dashboard (outputs/dashboard.html)"
	@echo "  make serve-dashboard    - Serve dashboard at http://localhost:8000 — VS Code 'Open in Browser' goes directly to charts"
	@echo "  make open-dashboard     - Generate dashboard and open it in the default browser"
	@echo "  make pipeline-local     - Run full local pipeline: transform -> model -> DW -> dashboard"
	@echo "  make pipeline-client    - Run pipeline for one client: CLIENT_CONFIG=... CLIENT_ID=... CLIENT_NAME=..."
	@echo "  make pipeline-all       - Run pipelines for all clients, serve combined landing page"
	@echo "  make airflow-up         - Start Airflow stack (webserver + scheduler)"
	@echo "  make airflow-down   - Stop Airflow stack"
	@echo "  make airflow-logs   - Tail Airflow scheduler logs"
	@echo "  make airflow-smoke  - Check the DAG loads and one task runs (after airflow-up)"

install:
	@echo "📦 Installing dependencies..."
	pip install --upgrade pip setuptools wheel
	pip install -c requirements-lock.txt -e .[dev,dashboard]
	@echo "✅ Dependencies installed"

# Without --upgrade, uv keeps the versions already in the lock file.
LOCK = uv pip compile --quiet --universal --python-version 3.11 --custom-compile-command "make lock" \
	requirements.txt requirements-dev.txt requirements-dashboard.txt requirements-notebooks.txt \
	--output-file requirements-lock.txt

lock:
	$(LOCK)

lock-upgrade:
	$(LOCK) --upgrade

lock-check: lock
	git diff --exit-code requirements-lock.txt

clean:
	@echo "🧹 Cleaning build artifacts..."
	rm -rf build dist .pytest_cache .mypy_cache .ruff_cache pylint-report.txt bandit-report.json
	find src tests airflow scripts .github -type d -name __pycache__ -prune -exec rm -rf {} +
	@echo "✅ Cleaned"

test:
	@echo "🧪 Running tests..."
	mkdir -p build/reports
	pytest tests/ -v --cov=src --cov-report=html:build/reports/htmlcov --cov-report=term-missing --cov-report=xml:build/reports/coverage.xml --junitxml=build/reports/junit-report.xml --cov-fail-under=95
	@echo "✅ Tests passed"

lint:
	@echo "🔍 Running linters..."
	ruff check src tests
	pylint src
	@echo "✅ Linting completed"

format:
	@echo "🪄 Formatting code..."
	ruff format src tests
	ruff check --fix src tests
	@echo "✅ Code formatted"

check-types:
	@echo "🔎 Type checking..."
	mypy src
	@echo "✅ Type checking passed"

quality:
	@echo "📊 Running code quality analysis..."
	bandit -r src -c pyproject.toml
	radon cc src -a -nb
	radon mi src -nb
	@echo "✅ Quality analysis completed"

pre-commit:
	@echo "🔗 Running pre-commit hooks..."
	pre-commit run --all-files
	@echo "✅ Pre-commit hooks passed"

check: lint check-types test quality
	@echo "✅ All checks passed"

run-jupyterlab:
	@echo "🧪 Starting JupyterLab on http://localhost:8888"
	pip install -q -c requirements-lock.txt -r requirements-notebooks.txt
	@echo "📝 Access: http://localhost:8888 (no password needed)"
	jupyter lab --ip=0.0.0.0 --port=8888 --no-browser --allow-root --NotebookApp.token='' --NotebookApp.password='' notebooks/

db-init:
	@echo "🗄️  Initializing database..."
	psql $$DATABASE_URL -f src/sql/ddl_create_tables.sql
	@echo "✅ Database initialized"

db-reset:
	@echo "🔄 Resetting database..."
	psql $$DATABASE_URL -c "DROP SCHEMA IF EXISTS insurance CASCADE;"
	psql $$DATABASE_URL -c "CREATE SCHEMA insurance;"
	psql $$DATABASE_URL -f src/sql/ddl_create_tables.sql
	@echo "✅ Database reset"

kaggle-load:
	@echo "📥 Loading Kaggle dataset (1,338 claims; the first download needs Kaggle credentials)..."
	python -m src.load --kaggle-config config/kaggle.yaml
	@echo "✅ Kaggle data loaded — run 'make pipeline-local' to generate the dashboard"

setup: install db-init kaggle-load
	@echo "✅ Full setup complete!"

dw-load:
	@echo "🏛️  Loading DuckDB data warehouse..."
	python -m src.dw_load
	@echo "✅ DW loaded → outputs/insurance_dw.duckdb"

dashboard:
	@echo "📊 Generating interactive HTML dashboard..."
	python -m src.generate_html_report \
		--output-dir outputs \
		--client-name "Insurance Analytics" \
		--out outputs/dashboard.html
	@echo "✅ Dashboard → outputs/dashboard.html"

open-dashboard: dashboard
	@echo "🌐 Opening dashboard in browser..."
	@if command -v xdg-open >/dev/null 2>&1; then \
		xdg-open outputs/dashboard.html; \
	elif command -v open >/dev/null 2>&1; then \
		open outputs/dashboard.html; \
	else \
		echo "Dashboard saved to outputs/dashboard.html — open it manually in your browser."; \
	fi

serve-dashboard:
	@echo "📊 Dashboard → http://localhost:8000  (VS Code 'Open in Browser' goes directly to charts)"
	@echo "   Press Ctrl+C to stop."
	python scripts/serve_dashboard.py --dir outputs

pipeline-local:
	@echo "🚀 Running full local pipeline (uses data already in PostgreSQL)..."
	@echo "   Tip: run 'make kaggle-load' first to load the Kaggle dataset."
	python -m src.transform --output-dir outputs
	python -m src.model     --output-dir outputs
	python -m src.dw_load   --output-dir outputs --dw-path outputs/insurance_dw.duckdb
	$(MAKE) dashboard
	@echo "✅ Local pipeline complete — run 'make serve-dashboard' to view results."

# Run the full pipeline for a single client.  Accepts variables:
#   CLIENT_CONFIG    — path to the client CSV or kaggle YAML config
#   CLIENT_ID        — short id used as the output sub-folder name
#   CLIENT_NAME      — human-readable name shown on the dashboard
#   KAGGLE_DATASET   — (optional) override active_dataset in kaggle.yaml
#   DATA_NOTE        — (optional) where the data comes from, shown on the dashboard
# Examples:
#   make pipeline-client CLIENT_CONFIG=config/clients/client_a.yaml CLIENT_ID=client_a CLIENT_NAME="Acme Health Plans"
#   make pipeline-client CLIENT_CONFIG=config/kaggle.yaml KAGGLE_DATASET=healthcare_admissions CLIENT_ID=client_b CLIENT_NAME="MedTrust Group"
# A client with data_as_of in its YAML is aged on that date, as in CI. RUN_DATE=... overrides it.
# A bad data_as_of stops the run: an empty RUN_DATE would age members to today.
pipeline-client: export RUN_DATE ?= $(shell python -m src.run_date --client $(CLIENT_ID))$(if $(filter-out 0,$(.SHELLSTATUS)),$(error Could not read data_as_of for $(CLIENT_ID)))
pipeline-client:
	@echo "🚀 [$(CLIENT_ID)] Loading data..."
	@if echo "$(CLIENT_CONFIG)" | grep -q 'clients/'; then \
		python -m src.load --client-config $(CLIENT_CONFIG); \
	else \
		python -m src.load --kaggle-config $(CLIENT_CONFIG) $(if $(KAGGLE_DATASET),--kaggle-dataset $(KAGGLE_DATASET),); \
	fi
	@echo "🚀 [$(CLIENT_ID)] Running transform → model → DW → dashboard..."
	python -m src.transform --output-dir outputs/$(CLIENT_ID)
	python -m src.model     --output-dir outputs/$(CLIENT_ID)
	python -m src.dw_load   --output-dir outputs/$(CLIENT_ID) --dw-path outputs/$(CLIENT_ID)/insurance_dw.duckdb
	python -m src.generate_html_report \
		--output-dir outputs/$(CLIENT_ID) \
		--client-name "$(CLIENT_NAME)" \
		--data-note "$(DATA_NOTE)" \
		--out outputs/$(CLIENT_ID)/dashboard.html
	@echo "✅ [$(CLIENT_ID)] Done → outputs/$(CLIENT_ID)/dashboard.html"

pipeline-all:
	@echo "🚀 Running pipeline for all clients..."
	$(MAKE) pipeline-client CLIENT_CONFIG=config/kaggle.yaml KAGGLE_DATASET=insurance_charges    CLIENT_ID=client_a CLIENT_NAME="Acme Health Plans"
	$(MAKE) pipeline-client CLIENT_CONFIG=config/kaggle.yaml KAGGLE_DATASET=healthcare_admissions CLIENT_ID=client_b CLIENT_NAME="MedTrust Group"
	$(MAKE) pipeline-client CLIENT_CONFIG=config/kaggle.yaml KAGGLE_DATASET=medicare_synthetic CLIENT_ID=client_c CLIENT_NAME="Medicare Synthetic 2009" DATA_NOTE="Synthetic data based on the CMS DE-SynPUF public files. Not real patients."
	@echo "✅ All pipelines complete — run 'make serve-dashboard' to view all dashboards."

airflow-up:
	@echo "🚀 Starting Airflow (webserver on http://localhost:8080)..."
	@command -v docker >/dev/null 2>&1 || \
		{ echo "Docker is not available here. Run this from a WSL/host terminal, not inside the dev container."; exit 1; }
	@docker network inspect insurance-analytics_insurance-network >/dev/null 2>&1 || \
		{ echo "Start the dev container first: Airflow uses its network to reach the db."; exit 1; }
	mkdir -p airflow/logs
	AIRFLOW_UID=$$(id -u) docker compose -f airflow/docker-compose-airflow.yml up -d --build
	@echo "✅ Airflow started — login: admin / admin"

airflow-down:
	@echo "⏹️  Stopping Airflow..."
	AIRFLOW_UID=$$(id -u) docker compose -f airflow/docker-compose-airflow.yml down
	@echo "✅ Airflow stopped"

airflow-logs:
	AIRFLOW_UID=$$(id -u) docker compose -f airflow/docker-compose-airflow.yml logs -f airflow-scheduler

airflow-smoke:
	bash .github/scripts/airflow_smoke_test.sh

#!/bin/bash
# Master initialization script for Insurance Analytics dev container
# Runs after container creation to set up environment and database

set -euo pipefail

# Export DATABASE_URL from devcontainer config
export DATABASE_URL="${DATABASE_URL:-postgresql://postgres:postgres@db:5432/insurdb}"
export PYTHONPATH="${PYTHONPATH:-/workspaces/insurance-analytics-project}"

echo "=================================================="
echo "🚀 Insurance Analytics - Dev Container Setup"
echo "=================================================="

# Step 1: Ensure .gitconfig is a regular file, not a directory.
# VS Code Dev Containers copies the host ~/.gitconfig into the container; if
# the host path was accidentally created as a directory this step prevents Git
# from failing with "Is a directory" / "unexpected end of parent stream".
echo "🔧 Cleaning up git configuration..."
for _gcfg in "${HOME:-/root}/.gitconfig" /home/vscode/.gitconfig; do
    if [ -d "$_gcfg" ]; then
        rm -rf "$_gcfg"
        touch "$_gcfg"
    fi
done
unset _gcfg
git config --global --add safe.directory /workspaces/insurance-analytics-project || true

# Step 2: Install Python dependencies
echo "📦 Installing Python dependencies..."
# Remove metadata left by an earlier editable install in this folder, so pip
# does not report the project as installed with missing dependencies.
rm -rf ./*.egg-info
# wheel is not upgraded: wheel 0.46+ needs packaging>=24, but safety 2.x
# (used by `make security`) pins packaging<22.
pip install --upgrade pip setuptools >/dev/null
pip install -r requirements.txt
pip install -e .[dev]

# Airflow is not installed here. Its constraint file downgrades SQLAlchemy,
# certifi, psutil and others below what this project needs. Run Airflow in its
# own containers instead: make airflow-up (airflow/docker-compose-airflow.yml).

# Step 3: Set up pre-commit hooks
echo "🔗 Setting up pre-commit hooks..."
pre-commit install --install-hooks || echo "⚠️  Pre-commit setup failed, continuing..."

# Step 4: Run database initialization
echo ""
if bash .devcontainer/init-db.sh; then
    echo "✅ Database initialization complete"
else
    echo "⚠️  Database initialization failed (DB may not be ready yet)."
    echo "    Run 'make setup' inside the container once PostgreSQL is available."
fi

#!/bin/bash

# Exit on error
set -e

echo "============================================="
echo "   Breathe ESG - Startup Launcher   "
echo "============================================="

# Get base path
BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Function to kill child processes on exit
cleanup() {
    echo ""
    echo "Stopping development servers..."
    kill $(jobs -p) 2>/dev/null || true
    echo "Done."
}
trap cleanup EXIT

# 1. Activate Python virtual environment and run migrations
echo "-> Validating Django database migrations..."
source "$BASE_DIR/venv/bin/activate"
python "$BASE_DIR/backend/manage.py" makemigrations ingestion
python "$BASE_DIR/backend/manage.py" migrate

# 2. Boot Backend Server
echo "-> Starting Django REST server at http://127.0.0.1:8000/ ..."
python "$BASE_DIR/backend/manage.py" runserver 8000 &

# 3. Boot Frontend Server
echo "-> Starting React Dev Server at http://localhost:5173/ ..."
cd "$BASE_DIR/frontend"
npm run dev -- --host &

# Wait for background jobs
wait

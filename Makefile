PYTHON := .venv/bin/python
PIP := .venv/bin/pip
PY := python3.11

.PHONY: setup run dashboard test lint clean

setup:
	$(PY) -m venv .venv
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt

run:
	$(PYTHON) -m scenariolab.cli all

dashboard:
	.venv/bin/streamlit run dashboard/app.py

test:
	$(PYTHON) -m pytest -q --cov=scenariolab --cov-report=term-missing

lint:
	.venv/bin/ruff check .

clean:
	rm -rf data/runs.csv data/events.csv data/telemetry.csv data/scenariolab.duckdb
	rm -rf artifacts/*.json artifacts/*.csv artifacts/*.md artifacts/*.png

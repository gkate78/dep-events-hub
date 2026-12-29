BLACK=black
RUFF=ruff
PYTEST=pytest
DOCKER_COMPOSE=docker compose

MYPY=mypy

.PHONY: test lint format check run compose backup

test:
	$(PYTEST) -q

lint:
	$(RUFF) check .

format:
	$(BLACK) .

# The same four checks CI runs, in the same order.
check:
	$(RUFF) check .
	$(BLACK) --check .
	$(MYPY)
	$(PYTEST) -q

run:
	streamlit run streamlit_app.py --server.address 0.0.0.0 --server.port $${PORT:-8501}

compose:
	$(DOCKER_COMPOSE) up --build

backup:
	python backup_runtime_data.py create

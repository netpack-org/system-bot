.PHONY: setup test run popup mock-app schema

UV ?= uv
PYTHON ?= 3.12

setup:
	$(UV) venv --python $(PYTHON) .venv
	$(UV) pip install --python .venv -e ".[local,dev]"
	.venv/Scripts/python -m playwright install chromium

schema:
	.venv/Scripts/python -m enquiry_agent.models.schema

test:
	.venv/Scripts/python -m pytest --cov=enquiry_agent --cov-report=term-missing

run:
	.venv/Scripts/python -m uvicorn enquiry_agent.api.app:app --host 127.0.0.1 --port 8000

popup:
	.venv/Scripts/python -m enquiry_agent.popup.launcher

mock-app:
	.venv/Scripts/python -m uvicorn tests.mock_app.server:app --host 127.0.0.1 --port 8010

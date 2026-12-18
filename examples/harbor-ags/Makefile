UV ?= uv
TASK ?= tasks/ags-smoke
JOBS_DIR ?= .local/jobs
REGISTRY_TYPE ?= personal
ENVD_REGISTRY_TYPE ?= personal

.PHONY: setup run test check build terminal-bench
setup:
	$(UV) sync --locked

run:
	$(UV) run --locked harbor run -p "$(TASK)" -a oracle -e harbor_ags.environment:AGSEnvironment --jobs-dir "$(JOBS_DIR)" --ek image_registry_type=$(REGISTRY_TYPE) --ek envd_image_registry_type=$(ENVD_REGISTRY_TYPE)

test:
	$(UV) run --locked pytest

check:
	$(UV) run --locked ruff check .
	$(UV) run --locked ruff format --check .
	$(UV) run --locked ty check

build:
	$(UV) build

terminal-bench:
	$(UV) run --locked python scripts/terminal_bench.py --registry-type "$(REGISTRY_TYPE)" --envd-registry-type "$(ENVD_REGISTRY_TYPE)"

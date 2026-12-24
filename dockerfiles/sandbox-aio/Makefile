VERSION ?= $(shell cat version)
DOCKER_REGISTRY ?= ccr.ccs.tencentyun.com/ags-image
CONTAINER_ENGINE ?= $(shell command -v podman >/dev/null 2>&1 && echo "podman" || echo "docker")
IMAGE := $(DOCKER_REGISTRY)/sandbox-aio:$(VERSION)

.PHONY: help build push run stop test

help:
	@echo "Targets:"
	@echo "  make build        Build $(IMAGE)"
	@echo "  make test         Start the container, run health checks, then run tests"
	@echo "  make push         Build, then push version/hash/latest tags"
	@echo "  make run          Run the image interactively"
	@echo "  make stop         Stop the local test container"
	@echo ""
	@echo "Variables:"
	@echo "  VERSION=$(VERSION)"
	@echo "  DOCKER_REGISTRY=$(DOCKER_REGISTRY)"
	@echo "  CONTAINER_ENGINE=$(CONTAINER_ENGINE)"

build:
	$(CONTAINER_ENGINE) build -t "$(IMAGE)" . --platform="linux/amd64"

push: build
	@echo "Getting image hash from $(IMAGE)..."
	@set -e; \
	IMAGE_HASH=$$($(CONTAINER_ENGINE) inspect --format='{{.Id}}' "$(IMAGE)" | cut -d: -f2 | cut -c1-12); \
	IMAGE_HASH_TAG="$(DOCKER_REGISTRY)/sandbox-aio:$$IMAGE_HASH"; \
	IMAGE_LATEST_TAG="$(DOCKER_REGISTRY)/sandbox-aio:latest"; \
	echo "Tagging and pushing: version=$(VERSION), hash=$$IMAGE_HASH, latest"; \
	$(CONTAINER_ENGINE) tag "$(IMAGE)" "$$IMAGE_HASH_TAG"; \
	$(CONTAINER_ENGINE) tag "$(IMAGE)" "$$IMAGE_LATEST_TAG"; \
	$(CONTAINER_ENGINE) push "$(IMAGE)"; \
	$(CONTAINER_ENGINE) push "$$IMAGE_HASH_TAG"; \
	$(CONTAINER_ENGINE) push "$$IMAGE_LATEST_TAG"

run:
	$(CONTAINER_ENGINE) run --rm -it \
		-p 127.0.0.1:9000:9000 \
		-p 127.0.0.1:49999:49999 \
		-p 127.0.0.1:49983:49983 \
		--name sandbox-aio \
		--privileged \
		"$(IMAGE)" bash

stop:
	@$(CONTAINER_ENGINE) stop sandbox-aio >/dev/null 2>&1 || true

test:
	@echo "Starting sandbox-aio test container..."
	@$(CONTAINER_ENGINE) rm -f sandbox-aio >/dev/null 2>&1 || true
	@$(CONTAINER_ENGINE) run -d --rm \
		-p 127.0.0.1:9000:9000 \
		-p 127.0.0.1:49999:49999 \
		-p 127.0.0.1:49983:49983 \
		--name sandbox-aio \
		--privileged \
		"$(IMAGE)"
	@trap '$(CONTAINER_ENGINE) stop sandbox-aio >/dev/null 2>&1 || true' EXIT; \
	trap 'exit 130' INT; \
	trap 'exit 143' TERM; \
	for url in http://127.0.0.1:9000/ping http://127.0.0.1:9000/health http://127.0.0.1:49983/health http://127.0.0.1:49999/health; do \
		echo "Waiting for $$url ..."; \
		ok=0; \
		for i in $$(seq 1 30); do \
			if curl -fsS "$$url" >/dev/null 2>&1; then ok=1; break; fi; \
			sleep 1; \
		done; \
		if [ "$$ok" != "1" ]; then echo "Health check failed: $$url"; exit 1; fi; \
	done; \
	echo "Running Go tests in test/..."; \
	(cd test && go test -count=1 -v ./...)

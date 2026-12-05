SHELL := /bin/bash
.DEFAULT_GOAL := help

-include .env.lab

COMPOSE  ?= docker compose
AGENT_DIR := agent
UV       := uv --project $(AGENT_DIR)
TF_ENV           ?= proxmox
TF_DIR           := terraform/envs/$(TF_ENV)
TF_SSH_AGENT      = $(if $(SSH_AUTH_SOCK),--env SSH_AUTH_SOCK=/ssh-agent --volume "$(SSH_AUTH_SOCK):/ssh-agent")
TF_PARALLELISM   ?= 6
TERRAFORM_IMAGE  ?= hashicorp/terraform:1.11.4
TF_DOCKER         = docker run --rm --interactive \
	--user $$(id -u):$$(id -g) \
	--env HOME=/tmp \
	--env TF_CLI_CONFIG_FILE=/workspace/terraform/provider-mirror.tfrc \
	--env TF_VAR_proxmox_api_token \
	--env YC_TOKEN \
	--env TF_PARALLELISM=$(TF_PARALLELISM) \
	--volume "$(CURDIR):/workspace" \
	--volume "$(CURDIR)/.terraform/providers:/provider-mirror:ro" \
	$(TF_SSH_AGENT) \
	--workdir "/workspace/$(TF_DIR)" \
	$(TERRAFORM_IMAGE)

.PHONY: help init sync lock lint fmt typecheck test test-validator check \
        up up-gpu down clean ps logs config \
        ch-init ch-shell ch-ensure up-full \
        load-rules observe correlate propose promote serve \
        dashboards smoke sync-pull tf-mirror tf-init tf-validate tf-console tf-plan tf-apply tf-output tf-destroy \
        ansible-inventory ansible-image ansible-check ansible-plan ansible-run \
        range-run-new range-run-end artex-ui simulate simulate-batch funnel

help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "\nTargets:\n"} /^[a-zA-Z0-9_-]+:.*##/ { printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

init: .env sync ## .env + uv sync

.env:
	@if [ ! -f .env ]; then cp .env.example .env; echo "  -> .env created from .env.example -- fill passwords"; fi

sync: ## uv sync --locked
	$(UV) sync --locked

lock: ## uv lock
	$(UV) lock

lint: ## ruff check + format
	cd $(AGENT_DIR) && uv run ruff check src
	cd $(AGENT_DIR) && uv run ruff format --check src

fmt: ## ruff format + fix
	cd $(AGENT_DIR) && uv run ruff format src
	cd $(AGENT_DIR) && uv run ruff check --fix src

typecheck: ## mypy
	cd $(AGENT_DIR) && uv run mypy src

test: ## pytest
	cd $(AGENT_DIR) && uv run pytest -q --tb=short

test-validator: ## Only Validator tests
	cd $(AGENT_DIR) && uv run pytest -q --tb=short -k validator

check: lint typecheck test ## Full check (lint + typecheck + test)

up: ## Start stack
	$(COMPOSE) up -d --build

up-gpu: ## Start stack with GPU profile
	$(COMPOSE) --profile gpu up -d --build

down: ## Stop stack
	$(COMPOSE) down

clean: ## Remove all volumes (needs CONFIRM=1)
	@if [ "$(CONFIRM)" = "1" ]; then \
		$(COMPOSE) down -v; \
		echo "  -> volumes removed"; \
	else \
		echo "  -> set CONFIRM=1 to actually remove volumes"; \
	fi

ps: ## Service status
	$(COMPOSE) ps

logs: ## Logs (SVC=<name>)
	$(COMPOSE) logs --tail=50 $(SVC)

config: ## Validate docker-compose.yml
	$(COMPOSE) config -q
	@echo "  -> config valid"

ch-init: ## Apply init scripts (env vars from .env are substituted)
	@test -f ./.env || { echo "  -> .env not found; run 'make init' first"; exit 1; }
	@for f in clickhouse/init/*.sql; do \
		echo "-> $$f"; \
		set -a; . ./.env; set +a; \
		envsubst < $$f | $(COMPOSE) exec -T clickhouse clickhouse-client --multiquery; \
	done

ch-shell: ## Connect to ClickHouse
	$(COMPOSE) exec clickhouse clickhouse-client

load-rules: ## Load static rules
	$(UV) run python -m agent.cli load-rules rules/static

observe: ## Run Observer once
	$(UV) run python -m agent.cli observe

correlate: ## Run Correlator once
	$(UV) run python -m agent.cli correlate

propose: ## Run Rule-Engine once
	$(UV) run python -m agent.cli propose

promote: ## Promote rule (ID=<uuid>)
	$(UV) run python -m agent.cli promote $(ID)

serve: ## Run scheduled agent (observer+correlator+rule-engine)
	$(UV) run python -m agent.cli serve

ui: ## Run operator Web UI locally (remote ClickHouse/LiteLLM)
	$(UV) run python -m agent.cli ui

SCENARIO ?= scenarios/simulation/reverse-shell.json
OUT_DIR ?= artifacts/simulation
simulate: ## Dry-run model triage over a simulated-event fixture (no ClickHouse)
	$(UV) run python -m agent.cli simulate $(SCENARIO) --output-dir $(OUT_DIR) $(if $(MODEL),--model $(MODEL),)

SCENARIO_DIR ?= scenarios/simulation
REPEAT ?= 3
simulate-batch: ## Repeat all simulation fixtures and write aggregate metrics
	$(UV) run python -m agent.cli simulate-batch $(SCENARIO_DIR) --output-dir $(OUT_DIR) --repeat $(REPEAT) $(if $(MODEL),--model $(MODEL),)

funnel: ## Detection funnel report (F0 raw events -> F1 incidents) from the range detector
	@test -f $(ANSIBLE_DIR)/.env || { echo "  -> ansible/.env missing; copy from ansible/.env.example and set CLICKHOUSE_URL"; exit 1; }
	@set -a; . ./$(ANSIBLE_DIR)/.env; set +a; \
	export CLICKHOUSE_PASSWORD=$$(sed -n 's/^[[:space:]]*AGENT_READER_PASS:[[:space:]]*"\{0,1\}\([^"]\{1,\}\)"\{0,1\}[[:space:]]*$$/\1/p' $(ANSIBLE_DIR)/secrets.yml); \
	test -n "$$CLICKHOUSE_PASSWORD" || { echo "  -> AGENT_READER_PASS not found in $(ANSIBLE_DIR)/secrets.yml"; exit 1; }; \
	$(UV) run python scripts/funnel.py $(FUNNEL_ARGS)

ch-ensure: ## Ensure ClickHouse schema (spend_logs, etc.)
	$(COMPOSE) exec -T litellm python3 -c "import asyncio; from litellm.rust_bridge.clickhouse import ClickHouseSpendStorage, spend_storage_config; s=ClickHouseSpendStorage(spend_storage_config()); asyncio.run(s.ensure_schema()); print('spend_logs schema ensured')"

up-full: up ch-init ch-ensure ## Start stack + init CH + ensure schema

smoke: ## End-to-end smoke test
	bash scripts/smoke.sh

dashboards: ## Regenerate Grafana dashboards (scripts/gen_dashboards.py)
	python3 scripts/gen_dashboards.py

sync-pull: ## Pull the remote project; preserve env and Terraform state (DRY_RUN=1)
	@set -a; . ./.env.lab; set +a; \
	test -n "$$LAB_SSH_HOST" || { echo "  -> LAB_SSH_HOST is required in .env.lab"; exit 1; }; \
	remote="$${LAB_SSH_USER:+$$LAB_SSH_USER@}$$LAB_SSH_HOST"; \
	project_dir="$${LAB_PROJECT_DIR:-~/appsecgate-lab}"; \
	dry_run=""; if [ "$(DRY_RUN)" = "1" ]; then dry_run="--dry-run --itemize-changes"; fi; \
	rsync -av --delete $$dry_run \
		--exclude='/.env' \
		--exclude='/.env.lab' \
		--exclude='.terraform/' \
		--exclude='*.tfstate' \
		--exclude='*.tfstate.*' \
		--exclude='terraform.tfvars' \
		--exclude='*.auto.tfvars' \
		--exclude='inventory.local.json' \
		"$$remote:$$project_dir/" ./

tf-mirror: ## Download pinned Terraform providers from GitHub for offline init
	@bash scripts/terraform-provider-mirror.sh

tf-init: tf-mirror ## Initialize Terraform in Docker (TF_ENV=proxmox|yandex)
	$(TF_DOCKER) init

tf-validate: ## Validate initialized Terraform configuration
	$(TF_DOCKER) validate

tf-console: ## Evaluate a Terraform expression (EXPR='var.datastore_id')
	@test -n "$(EXPR)" || { echo "  -> EXPR is required, for example EXPR='var.datastore_id'"; exit 1; }
	@printf '%s\n' "$(EXPR)" | $(TF_DOCKER) console -no-color

tf-plan: ## Show Terraform changes without applying them
	@if [ "$(TF_ENV)" = "proxmox" ] && [ -z "$(SSH_AUTH_SOCK)" ]; then \
		echo "  -> SSH_AUTH_SOCK is required: load the PVE key with ssh-add first"; \
		exit 1; \
	fi
	$(TF_DOCKER) plan

tf-apply: ## Apply Terraform (requires APPROVE=terraform-apply)
	@if [ "$(TF_ENV)" = "proxmox" ] && [ -z "$(SSH_AUTH_SOCK)" ]; then \
		echo "  -> SSH_AUTH_SOCK is required: load the PVE key with ssh-add first"; \
		exit 1; \
	fi
	@if [ "$(APPROVE)" != "terraform-apply" ]; then \
		echo "  -> refused: review the plan, then run 'make tf-apply TF_ENV=$(TF_ENV) APPROVE=terraform-apply' after explicit approval"; \
		exit 1; \
	fi
	$(TF_DOCKER) apply

tf-output: ## Print Terraform inventory JSON
	@$(TF_DOCKER) output -raw inventory_json

ANSIBLE_DIR        := ansible
ANSIBLE_INVENTORY  := $(TF_DIR)/inventory.local.json
ANSIBLE_IMAGE      ?= appsecgate-ansible:2.17.7
# Inventory JSON path the container reads (repo-relative); ansible-check
# overrides it with the test fixture.
RANGE_INVENTORY_FILE ?= $(ANSIBLE_INVENTORY)
ANSIBLE_SSH_AGENT   = $(if $(SSH_AUTH_SOCK),--env SSH_AUTH_SOCK=/ssh-agent --volume "$(SSH_AUTH_SOCK):/ssh-agent")
ANSIBLE_ETC        := /tmp/appsecgate-ansible-$(shell id -u)
# Ansible runs in a pinned Docker image, same pattern as TF_DOCKER: repo
# mounted at /workspace, HOME redirected, SSH agent socket forwarded (the
# ProxyJump for attacker/targets/egress authenticates through it). The
# container runs as the host uid, so a synthetic /etc/passwd+/etc/group is
# mounted — ssh(1) aborts with "No user exists for uid" otherwise.
ANSIBLE_DOCKER      = docker run --rm --interactive \
	--user $$(id -u):$$(id -g) \
	--env HOME=/tmp \
	--env ANSIBLE_CONFIG=/workspace/ansible/ansible.cfg \
	--env ANSIBLE_LOCAL_TEMP=/tmp/ansible-tmp \
	--env RANGE_INVENTORY_FILE=/workspace/$(RANGE_INVENTORY_FILE) \
	$(ANSIBLE_SSH_AGENT) \
	--volume "$(ANSIBLE_ETC)/passwd:/etc/passwd:ro" \
	--volume "$(ANSIBLE_ETC)/group:/etc/group:ro" \
	--volume "$(CURDIR):/workspace" \
	--workdir "/workspace/ansible" \
	$(ANSIBLE_IMAGE)
ANSIBLE_SECRETS     = -e @/workspace/ansible/secrets.yml
# Extra playbook args, e.g. ANSIBLE_EXTRA_ARGS='-e router_bootstrap_egress=true'
# opens the temporary package/registry egress window on the router (close it
# by re-running without the flag).
ANSIBLE_EXTRA_ARGS ?=
# Playbook for ansible-run (site.yml by default; range-run targets override).
ANSIBLE_PLAYBOOK   ?= playbooks/site.yml

_ansible-id-files:
	@mkdir -p $(ANSIBLE_ETC)
	@printf 'root:x:0:0:root:/root:/bin/sh\noperator:x:%s:%s:operator:/tmp:/bin/sh\n' \
		"$$(id -u)" "$$(id -g)" > $(ANSIBLE_ETC)/passwd
	@printf 'root:x:0:\noperator:x:%s:\n' "$$(id -g)" > $(ANSIBLE_ETC)/group

ansible-image: ## Build the pinned Ansible image (local only, never pushed)
	docker build --file $(ANSIBLE_DIR)/docker/Dockerfile --tag $(ANSIBLE_IMAGE) $(ANSIBLE_DIR)

ansible-inventory: ## Refresh gitignored inventory.local.json via tf-output
	@$(MAKE) --no-print-directory tf-output TF_ENV=$(TF_ENV) | sed -n '/^{/,$$p' > $(ANSIBLE_INVENTORY)
	@grep -q '^{' $(ANSIBLE_INVENTORY) || { \
		echo "  -> tf-output produced no JSON (terraform state lives on the operator host?)"; \
		rm -f $(ANSIBLE_INVENTORY); exit 1; }
	@echo "  -> $(ANSIBLE_INVENTORY) refreshed (gitignored)"

ansible-check: ## Local-only Ansible validation (no remote changes)
	python3 -m py_compile $(ANSIBLE_DIR)/inventory/range.py
	@docker image inspect $(ANSIBLE_IMAGE) >/dev/null 2>&1 || { \
		echo "  -> $(ANSIBLE_IMAGE) not found; run 'make ansible-image' first"; exit 1; }
	$(MAKE) --no-print-directory _ansible-check-docker RANGE_INVENTORY_FILE=agent/tests/fixtures/range_inventory.json

_ansible-check-docker: _ansible-id-files
	@$(ANSIBLE_DOCKER) python3 /workspace/ansible/inventory/range.py --list > /dev/null
	@echo "  -> inventory script OK (fixture dry-run, in container)"
	@$(ANSIBLE_DOCKER) ansible-playbook --syntax-check playbooks/site.yml
	@$(ANSIBLE_DOCKER) ansible-playbook --syntax-check playbooks/range-run.yml
	@echo "  -> playbook syntax OK"

ansible-plan: _ansible-id-files ## Dry-run playbooks (--check --diff); no changes applied
	@test -n "$(SSH_AUTH_SOCK)" || { echo "  -> SSH_AUTH_SOCK is required: load the range key with ssh-add first"; exit 1; }
	@test -f $(ANSIBLE_INVENTORY) || { echo "  -> run 'make ansible-inventory' first"; exit 1; }
	@test -f $(ANSIBLE_DIR)/secrets.yml || { echo "  -> ansible/secrets.yml missing; copy from secrets.yml.example"; exit 1; }
	@docker image inspect $(ANSIBLE_IMAGE) >/dev/null 2>&1 || { \
		echo "  -> $(ANSIBLE_IMAGE) not found; run 'make ansible-image' first"; exit 1; }
	$(ANSIBLE_DOCKER) ansible-playbook --check --diff $(ANSIBLE_SECRETS) $(ANSIBLE_EXTRA_ARGS) playbooks/site.yml

ansible-run: _ansible-id-files ## Apply playbooks to the range (requires APPROVE=ansible-run)
	@if [ "$(APPROVE)" != "ansible-run" ]; then \
		echo "  -> refused: review 'make ansible-plan', then run 'make ansible-run APPROVE=ansible-run' after explicit approval"; \
		exit 1; \
	fi
	@test -n "$(SSH_AUTH_SOCK)" || { echo "  -> SSH_AUTH_SOCK is required: load the range key with ssh-add first"; exit 1; }
	@test -f $(ANSIBLE_INVENTORY) || { echo "  -> run 'make ansible-inventory' first"; exit 1; }
	@test -f $(ANSIBLE_DIR)/secrets.yml || { echo "  -> ansible/secrets.yml missing; copy from secrets.yml.example"; exit 1; }
	@docker image inspect $(ANSIBLE_IMAGE) >/dev/null 2>&1 || { \
		echo "  -> $(ANSIBLE_IMAGE) not found; run 'make ansible-image' first"; exit 1; }
	$(ANSIBLE_DOCKER) ansible-playbook --diff $(ANSIBLE_SECRETS) $(ANSIBLE_EXTRA_ARGS) $(ANSIBLE_PLAYBOOK)

# --- ARTEX experiment runs ---------------------------------------------------
# Every run starts from a clean base: the ARTEX Postgres volume is dropped
# (agent memory), target fixtures are recreated with fresh volumes, and the
# analysis window is recorded in security_logs.range_runs on the detector.
# The last run id is kept in the gitignored .range-run-id for range-run-end.
RANGE_RUN_ID_FILE := .range-run-id

range-run-new: ## Start an ARTEX run from a clean base (requires APPROVE=range-run-new)
	@if [ "$(APPROVE)" != "range-run-new" ]; then \
		echo "  -> refused: this WIPES the ARTEX database and target fixture state."; \
		echo "  -> re-run with 'make range-run-new APPROVE=range-run-new' after explicit approval"; \
		exit 1; \
	fi
	@run_id=$$(date -u +%Y%m%d-%H%M%S) && \
	echo "$$run_id" > $(RANGE_RUN_ID_FILE) && \
	echo "  -> run_id=$$run_id (stored in $(RANGE_RUN_ID_FILE))" && \
	$(MAKE) --no-print-directory ansible-run APPROVE=ansible-run \
		ANSIBLE_PLAYBOOK=playbooks/range-run.yml \
		ANSIBLE_EXTRA_ARGS='-e range_run_action=new -e run_id='"$$run_id"

range-run-end: ## Close the analysis window of the last range-run-new
	@test -f $(RANGE_RUN_ID_FILE) || { echo "  -> no $(RANGE_RUN_ID_FILE); run 'make range-run-new' first"; exit 1; }
	$(MAKE) --no-print-directory ansible-run APPROVE=ansible-run \
		ANSIBLE_PLAYBOOK=playbooks/range-run.yml \
		ANSIBLE_EXTRA_ARGS='-e range_run_action=end -e run_id='"$$(cat $(RANGE_RUN_ID_FILE))"

artex-ui: ## SSH tunnels to the ARTEX web UI: http://127.0.0.1:8787 (API :8788)
	@test -f $(ANSIBLE_INVENTORY) || { echo "  -> run 'make ansible-inventory' first"; exit 1; }
	@test -n "$(SSH_AUTH_SOCK)" || { echo "  -> SSH_AUTH_SOCK is required"; exit 1; }
	@ips=$$(python3 -c 'import json,sys; d=json.load(open("$(ANSIBLE_INVENTORY)")); \
		print(d["range-router"]["address"], d["attacker-host"]["address"])') && \
	set -- $$ips && \
	echo "  -> ARTEX UI: http://127.0.0.1:8787 (Ctrl-C to close)" && \
	ssh -N -L 8787:127.0.0.1:8787 -L 8788:127.0.0.1:8788 -J "labops@$$1" "labops@$$2"

tf-destroy: ## Destroy Terraform infrastructure (requires APPROVE=terraform-destroy)
	@if [ "$(APPROVE)" != "terraform-destroy" ]; then \
		echo "  -> refused: run 'make tf-destroy TF_ENV=$(TF_ENV) APPROVE=terraform-destroy' only after explicit approval"; \
		exit 1; \
	fi
	$(TF_DOCKER) destroy

# Remote lab debugging

## Boundaries

The deployed laboratory uses the logical alias `appsecgate-lab`, with the
project in `~/appsecgate-lab` on the remote SSH host.

- Do not start local Compose infrastructure or the local smoke test.
- The agent may run and be debugged locally only when ClickHouse, LiteLLM, and
  all other infrastructure endpoints point to the remote laboratory.
- Before any local agent run, obtain explicit approval, stop the remote
  `agent-observer`, and confirm that it is stopped. Never run local and remote
  agents concurrently. Stop the local agent before restarting the remote one;
  the remote restart also requires explicit approval.
- Normal local-agent writes through the existing `agent_*` accounts are
  allowed. Every other remote mutation requires explicit operator approval
  immediately before execution, including synchronization, deployment,
  container operations, configuration changes, and administrative DB writes.
- Read-only inspection does not grant approval for a mutation. Approval for
  one remote command does not cover another command.
- LLM requests go through LiteLLM at `:4000/v1`; direct Ollama access is not
  the laboratory test path.
- Never copy credentials into the parameter file or tracked documentation.

## Data safety

- Never delete or modify irrecoverable data or source-of-truth tables.
- `litellm.spend_logs` is SELECT-only. Do not insert, update, delete, alter,
  truncate, drop, optimize, or otherwise rewrite it or its data.
- Views and materialized views may be created, changed, or recreated with
  explicit approval when their contents are recoverable derived data. This
  permission never extends to their source tables or irrecoverable destination
  data.
- Do not treat a materialized view as permission to modify the table it reads
  from. Backfills and rebuilds must not duplicate or overwrite protected data.

## Local parameter mapping

Create `.env.lab` manually in the repository root. The file is user-managed,
contains no credentials, and is excluded by `.gitignore`. Replace
`<lab-host>` with the operator-supplied SSH address. If a reusable template is
needed, save the same placeholder block as `.env.lab.example` manually too.

```bash
LAB_HOST_ALIAS=appsecgate-lab
LAB_SSH_HOST=<lab-host>
LAB_SSH_USER=
LAB_PROJECT_DIR=~/appsecgate-lab
TF_ENV=proxmox

LAB_LITELLM_URL="http://<lab-host>:4000/v1"
LAB_PROMETHEUS_URL="http://<lab-host>:9090"
LAB_GRAFANA_URL="http://<lab-host>:3000"
LAB_CLICKHOUSE_HTTP_URL="http://<lab-host>:8123"
LAB_CLICKHOUSE_MCP_URL="http://<lab-host>:8000"
LAB_AGENT_METRICS_URL="http://<lab-host>:9101/metrics"
```

Leave `LAB_SSH_USER` empty when the local SSH configuration already selects
the user. Keep `TF_ENV` unquoted: Make reads it directly from `.env.lab`, while
the synchronization recipe sources the same file through the shell. The real
RFC1918 address, SSH user, and credentials must not be added to tracked files.
The working `.env` remains a separate secret store and must not be read or
edited by agents.

## One-way project synchronization

Preview and then pull the remote project into the repository root:

```bash
make sync-pull DRY_RUN=1
make sync-pull
```

The command uses `LAB_SSH_HOST`, optional `LAB_SSH_USER`, and
`LAB_PROJECT_DIR` from `.env.lab`. It mirrors remote deletions but preserves
local `.env`, `.env.lab`, Terraform variable files, state, provider plugins,
and `inventory.local.json`. It never adds `--delete-excluded`.

## Local agent execution

1. Obtain approval and stop the remote `agent-observer`; confirm that it is
   stopped. Do not proceed if its state cannot be confirmed.
2. Load the non-secret mapping and point the local agent at remote services:

   ```bash
   set -a
   source .env.lab
   set +a

   export CLICKHOUSE_HOST="${LAB_SSH_HOST}"
   export LITELLM_BASE_URL="http://${LAB_SSH_HOST}:4000"
   ```

3. Ensure the required credentials already exist in the user-managed `.env`.
   Agents must not read, copy, or edit that file manually.
4. Run the required local command, for example `make observe` for one observer
   iteration or `make serve` for the scheduled local agent.
5. After debugging, stop the local agent. Restart the remote `agent-observer`
   only with separate explicit approval.

Local `make up`, `make up-full`, `make up-gpu`, `make up-automation`, `make down`,
`make clean`, and `make smoke` remain forbidden. Remote `make load-rules`, `make promote`, schema
changes, and other administrative writes require separate explicit approval.

## Read-only inspection

After creating the local mapping, a service-status check can be run without
starting any local services:

```bash
set -a
source .env.lab
set +a

lab_ssh="${LAB_SSH_USER:+${LAB_SSH_USER}@}${LAB_SSH_HOST}"
ssh "${lab_ssh}" "cd ${LAB_PROJECT_DIR} && docker compose ps"
```

Do not turn this into deployment, synchronization, restart, or cleanup without
separate approval for the specific remote mutation.

## Parameter sources

The alias and remote-infrastructure conventions follow the `appsecgate-mcp`
publication policy in `docs/adr/README.md` and ADR-0019. Its ADR-0016 records
the remote project directory and the LiteLLM-only LLM path. The LiteLLM and
Prometheus URLs match `experiments/tp-0001/resources.json`; the remaining ports
match this repository's `docker-compose.yml`.

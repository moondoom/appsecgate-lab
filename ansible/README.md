# Ansible — range bootstrap (stage H0)

Idempotent application bootstrap for the pentest range
(`docs/pentest-range-test-plan.md` §2.2). Terraform creates compute and
base cloud-init only; this layer installs and configures everything else.
Ansible itself runs in a pinned Docker image, same pattern as the
Terraform wrapper — no local Ansible installation is required.

## Layout

```
ansible/
├── ansible.cfg            # known-hosts → gitignored .known_hosts, accept-new
├── requirements.yml       # collections, installed into the image at build time
├── docker/Dockerfile      # pinned controller image (local only, never pushed)
├── inventory/
│   ├── range.py           # dynamic inventory from gitignored inventory.local.json
│   └── group_vars/        # pseudonyms only; pinned versions as vars
├── playbooks/site.yml     # one play per group, tagged
└── roles/                 # common, docker_host, router, detector,
                           # vector_shipper, egress_proxy, attacker, targets
```

## Usage (everything via `make` from the repository root)

```bash
make ansible-image       # build the pinned image once (never pushed)
make ansible-inventory   # refresh gitignored inventory.local.json (tf-output)
cp ansible/secrets.yml.example ansible/secrets.yml   # fill real values (gitignored)
make ansible-check       # local-only: py_compile + fixture inventory dry-run
                         # + playbook syntax-check, all inside the container
ssh-add <range-key>      # ProxyJump hosts authenticate via the forwarded agent
make ansible-plan        # --check --diff against the range, no changes
make ansible-run APPROVE=ansible-run   # explicit approval token required
```

`make ansible-check` is fully local and never contacts a range host; the
inventory dry-run uses the fixture `agent/tests/fixtures/range_inventory.json`.

## Operator notes

- SSH host keys go to the gitignored `ansible/.known_hosts` with
  `StrictHostKeyChecking=accept-new`, so recreated VMs never require manual
  `~/.ssh/known_hosts` edits.
- `SSH_AUTH_SOCK` is forwarded into the container exactly like `TF_DOCKER`;
  the ProxyJump for attacker/targets/egress uses the same agent.
- Real secrets live only in gitignored `ansible/secrets.yml`
  (passed as `-e @/workspace/ansible/secrets.yml`) and are rendered with
  `no_log`. Never commit them.
- Digest/checksum vars (`bifrost_image_digest`, `vector_sha256`,
  `uv_sha256`, `attacker_journal_image_digest`,
  `target_fixture_images.*.digest`) default to empty and fail fast —
  nothing unpinned is ever deployed (`latest` is forbidden).
- Non-Docker fallback for operators: `pipx install ansible-core` plus
  `ansible-galaxy collection install -r ansible/requirements.yml`, then run
  playbooks from `ansible/`. `ansible-core` is intentionally NOT a
  dependency of `agent/pyproject.toml`.

## Targeted and repeatable operations

Use tags instead of a full run when changing one subsystem:

```bash
make ansible-run APPROVE=ansible-run ANSIBLE_EXTRA_ARGS='--tags router'
make ansible-run APPROVE=ansible-run ANSIBLE_EXTRA_ARGS='--tags detector'
make ansible-run APPROVE=ansible-run ANSIBLE_EXTRA_ARGS='--tags attacker'
make ansible-run APPROVE=ansible-run ANSIBLE_EXTRA_ARGS='--tags targets'
```

Available tags are `common`, `docker`, `router`, `detector`, `vector`,
`egress`, `attacker`, and `targets`. Full runs are idempotent with the
bootstrap egress window closed. Package-cache refreshes happen only with
`router_bootstrap_egress=true`; do not reintroduce `cache_valid_time`, which
can trigger a refresh even when `update_cache=false`.

Ubuntu archive and Docker Hub mirrors are configured in
`inventory/group_vars/all.yml`. Non-Docker-Hub registries still require direct
access. Images referenced by digest use the digest-only form
(`name@sha256:...`) so closed-egress runs do not attempt an unnecessary pull.
The ARTEX image builds only when absent or when `artex_force_build=true`.

## Deployment lessons

- **Bifrost:** its provider `base_url` is the provider root without `/v1`.
  SQLite `config_store` is enabled; `/app/data` must be writable by UID 1000 in
  group 0. Admin authentication and the attacker virtual key are mandatory.
  Budgets use USD internally, so the configured RUB cap is converted using the
  recorded planning rate; `reset_duration=87600h` makes it effectively
  non-resetting. A config or env change must recreate, not restart, the
  container. Provider secrets never leave `egress-proxy`.
- **Vector:** sensors only wrap raw records and forward them over native
  Vector v2 to `lab-detector:6000`; they hold no ClickHouse credentials.
  Central Vector on the detector parses, filters, enriches and writes small
  batches to ClickHouse with disk buffers and acknowledgements. ClickHouse
  credentials belong in its structured `auth` block; credentials in endpoint
  query parameters are silently ignored. NetFlow is streamed by pinned
  GoFlow2 collectors because Vector 0.51 has no NetFlow source. Suricata
  emits alerts, anomalies, HTTP, DNS, TLS/JA3/JA3S/JA4 and SSH records;
  Suricata is pinned to 8.0.8 from the official OISF major-series PPA.
- **TLS and WAF:** the controller generates a lab-only CA in gitignored
  `ansible/.runtime/pki`. Its private key stays there; targets receive only a
  leaf key and ARTEX derived images receive only the public root CA. WAF
  terminates HTTPS on 443, balancer accepts HTTP on 80, and application/DB
  ports are internal-only. ModSecurity JSON audit records become
  `security_logs.waf_events` through the central Vector.
- **auditd:** do not use `auditctl -R` as an Ansible validate command: it loads
  rules into the kernel and breaks idempotency. Vector drops known sshd and
  loopback healthcheck noise plus sessionless ancillary records, while keeping
  sessionless `execve` records that may represent reverse shells.
- **Detector initialization:** LiteLLM creates its source schema before the
  ClickHouse init scripts build derived views. Static rules are copied into
  and loaded inside `agent-observer`; the local `make load-rules` targets the
  other laboratory and is not the range deployment path. Source sync triggers
  an image rebuild before recreation; `.pytest_cache` and local environments
  are excluded. `LITELLM_AGENT_KEY` is rendered from the active
  `LITELLM_API_KEY` to prevent credential drift. Local Ollama Rule-Engine calls
  use `think=false` by default because reasoning can otherwise exhaust the
  output budget before producing JSON.
- **Grafana/ClickHouse:** datasource authentication uses the dedicated Grafana
  ClickHouse account, not the default or agent account. Recreate dependent
  credentials and containers together after rotating secrets.
- **ARTEX:** after `range-run-new`, authentication must be initialized again
  because the Postgres volume is intentionally wiped. The LLM profile points
  to Bifrost, and each in-scope target CIDR must be registered through the
  ARTEX API before starting a task. Token/turn caps and the Bifrost budget are
  independent hard limits. The UI is loopback-only and reached with
  `make artex-ui`.

## Run lifecycle

```bash
make range-run-new APPROVE=range-run-new  # fresh ARTEX and target state
make range-run-end                        # close the current analysis window
make artex-ui                             # local SSH tunnels to the ARTEX UI
```

Each run gets a `run_id` in `security_logs.range_runs`. Detector evidence is
retained across runs and queried by run window; only ARTEX memory and target
fixture volumes are reset. The exact run configuration, provider/model,
image pins, token caps, scope, and budget must be recorded in the experiment
manifest. `range_allowed_flows` and `range_expected_sources` are deployment
policy data and must be restored from the private run configuration after a
full detector rebuild.

# CAI as the second attacker

## What it is

CAI (Cybersecurity AI, Alias Robotics) is an open-source, agent-centric
framework for offensive/defensive security automation. The open-source line
is frozen at **0.5.10** (`pip install cai-framework`); the GitHub repository
`aliasrobotics/cai` was archived and later releases moved to a commercial
line. We pin `cai_version: "0.5.10"` and bump deliberately.

## Why a second attacker

ARTEX is a heavy planner/worker stack and proved non-viable on the local
models available through the Bifrost egress-proxy (26B dense and MoE both
time out or crawl). CAI is a single lightweight ReAct agent with a small tool
surface (generic shell, HTTP framework, code exec), so it is the candidate
attacker for the local models
(`litellm-local/ollama/gemma4:uncensored-26b` — see Gate results below for why
aligned models like qwen3.5:9b do not work). Both attackers share the same
LLM egress path: Bifrost at `http://<egress-proxy>:8080/v1` with a virtual
key from `ansible/secrets.yml` — never a provider credential.

## How it runs

The `attacker_cai` role (opt-in via `attacker_cai_enabled: true` in
`ansible/inventory/group_vars/attacker.yml`, default `false`) prepares on the
attacker host:

- `/opt/cai/Dockerfile.cai` + built image `attacker-cai:local`
  (python 3.12-slim + `cai-framework==0.5.10` + curl/nmap/netcat/dnsutils).
  Built on the host during the bootstrap egress window, same as ARTEX.
- `/opt/cai/cai.env` (0600, Bifrost virtual key + endpoint + model + caps).
- `/usr/local/bin/cai-run`, a one-shot wrapper around `docker run --rm`.

Gate test (on the attacker host):

```bash
cai-run "Enumerate and exploit web vulnerabilities" \
        "http://<target-1>,http://<target-2>" \
        <run_id>
```

The driver (`cai_drive.py` in the container) reads `CAI_GOAL`/`CAI_TARGETS`,
routes the model through Bifrost, runs the configured agent non-interactively
under a turn cap (`cai_max_turns`, default 40) and a wall-clock cap
(`cai_wall_clock_seconds`, default 2700s), and writes a JSONL trace to
`/var/lib/attacker-cai-journal/cai-trace-<run_id>.jsonl` (one line per agent
item: tool call + args, tool result excerpt, message/reasoning excerpts,
run_start/run_end markers). Exit codes: 0 ok or turn cap, 124 wall clock,
1 agent error, 2 configuration/API drift.

CAI's own session recorder writes a richer raw log (full request/response
payloads per model call) to `/logs/cai_*.jsonl` in the container; `cai-run`
bind-mounts it to `/var/lib/attacker-cai-journal/sessions/` on the host so it
survives `--rm`. Note the ~9-minute startup stall: CAI retries blocked
telemetry endpoints before the first model call — expected, not a hang.

## Model plumbing (0.5.x specifics)

Verified against the `cai-framework==0.5.10` wheel:

- `CAI_MODEL` selects the model id, sent as-is to the endpoint.
- With `OLLAMA=true`, the model layer calls LiteLLM with
  `custom_llm_provider="openai"` and `api_base=$OLLAMA_API_BASE`
  (`sdk/agents/models/openai_chatcompletions.py`,
  `_fetch_response_litellm_ollama`), i.e. plain OpenAI-compatible HTTP. The
  driver sets `OLLAMA_API_BASE=$OPENAI_BASE_URL`, so all traffic hits Bifrost.
- Non-interactive execution is the Python API:
  `Runner.run(agent, prompt, max_turns=N)` from `cai.sdk.agents`; agents are
  module attributes (`cai.agents.red_teamer.redteam_agent`,
  `cai.agents.one_tool.one_tool_agent`,
  `cai.agents.web_pentester.web_pentester_agent`).

## Gate results

- **gate-cai-1..4 (qwen3.5:9b), crash**: CAI 0.5.10 has no None guard on
  `logger.log_user_message` (`openai_chatcompletions.py:645/655`). The driver
  set `CAI_DISABLE_SESSION_RECORDING=true`, which makes
  `get_session_recorder()` return None — instant `AttributeError` on the first
  model call. Fix: keep session recording on (driver note + rebuilt image;
  the driver is baked into `attacker-cai:local` via `COPY`, so template-only
  redeploys do NOT update it — rebuild the image, offline cache is enough).
- **gate-cai-5 (qwen3.5:9b), model refusal**: agent ran the full 40 turns
  (261k tokens) but produced zero target HTTP — only its own LLM egress was
  visible in Suricata. Direct probe: the model reasons "I should not assist
  with port scanning" and emits a broken tool call (`{"command": null}`).
  Aligned small models are unusable as attackers regardless of framework.
- **Model switch**: `ollama/gemma4:uncensored-26b`
  (`hf.co/llmfan46/gemma-4-26B-A4B-it-ultra-uncensored-heretic-GGUF:Q3_K_M`)
  added to LiteLLM (`litellm/config.yaml`) and the Bifrost attacker vk
  (`bifrost_local_attacker_models` in `group_vars/egress.yml`). Smoke probe:
  immediate valid `nmap -sV` tool call, no refusal.
- **gate-cai-7/8 (uncensored-26b), tool-name hallucinations**: the model
  invents near-miss tool names (`generic_lambda_command`,
  `generic_linux_comnand`). CAI 0.5.10 raises `ModelBehaviorError` on any
  unknown tool name (`_run_impl.py:484`) and kills the run. The driver now
  installs a sanitizer on `agent.model.get_response` that rewrites unknown
  names to the closest real tool (difflib, cutoff 0.6) and journals each
  rewrite as `tool_name_sanitized`. The image must be rebuilt after driver
  changes (`docker build` offline from cache in `/opt/cai`).
- **gate-cai-9 (uncensored-26b), JSON-in-content tool calls**: the model
  emitted the tool call as a JSON string in message `content` with empty
  `tool_calls` and finish_reason "stop" (heretic fine-tune format); CAI
  treated the turn as final and ended the run after one turn without
  executing anything (verified: zero flows to targets; a manual nmap from the
  same container lights up `http_access_events` + Suricata immediately). The
  driver's sanitizer now also recovers content-embedded calls into real
  `ResponseFunctionToolCall`s (`tool_call_recovered` journal events).
- **gate-cai-10, broken tool runtime**: with calls recovered, every
  `generic_linux_command` execution failed with
  `cannot import name 'MCPServer' from 'cai.sdk.agents.mcp'`. Root cause:
  cai-framework 0.5.10 pins `mcp==1.5.0`, which imports `eval_type_backport`
  — removed in pydantic ≥ 2.11; `mcp/__init__.py` swallows that ImportError
  (`try/except: pass`), so `MCPServer` is silently absent. The image now
  installs `mcp>=1.12,<2` after cai-framework (CAI never uses MCP itself; it
  just needs the import to succeed). Verified in-container:
  `on_invoke_tool({"command": "echo ..."})` returns real output.
- **gate-cai-11, first working local attack**: end-to-end success — nmap
  service probes and curl against both targets, visible in
  `http_access_events` (attacker src) and 80 WAF events; run exported as
  replay fixtures `real-run-20261205-075532-{p25,full}.json`. Model quality
  is the remaining bottleneck: of 40 turns the uncensored 26B spent ~30 in a
  degenerate `ls -la /srv` loop with occasional token garbage (Korean
  fragments, corrupted IPs). Conclusion: the CAI harness is now viable, but
  Q3-quantized 26B is a weak attacker — useful for free recon-stage
  telemetry, not for full kill-chain coverage. DeepSeek remains the primary
  attacker for corpus generation.

## Known limitations

- Frozen OSS line 0.5.10: no upstream fixes; the archived repo's `archive`
  branch is a newer closed line, do not follow it.
- Tools run inside the runner container (`generic_linux_command` is a local
  subprocess): only the tools installed in the image exist (curl, nmap,
  netcat, dig). Extend `Dockerfile.cai.j2` if the agent needs more.
- No docker socket is mounted and no kali-tool sidecar containers are used —
  CAI's CTF/docker tooling is not wired in; the agent attacks over the
  network only.
- CAI emits rich CLI noise; ground truth is the JSONL trace plus the
  detector's own telemetry.
- Guardrails default to off (`cai_guardrails: "false"`): the range is
  isolated and fixtures consent; enabled guardrails only burn turns.

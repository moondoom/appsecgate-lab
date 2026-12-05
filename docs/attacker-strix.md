# Strix as the third attacker

## What it is

[Strix](https://github.com/usestrix/strix) (`strix-agent` on PyPI) is an
autonomous AI pentest agent: a root LLM agent with a real tool sandbox
(terminal, browser, HTTP proxy) that files vulnerability reports. It runs
headless via `strix --non-interactive --target <url> --instruction "..."`.
The role `ansible/roles/attacker_strix/` packages it as a dockerized one-shot
runner on the attacker host, mirroring `attacker_cai` exactly: env template,
Dockerfile template, `strix-run.sh` wrapper, JSONL-journaling driver,
group_vars knobs, and a guard flag in `site.yml`.

## Why a third attacker

ARTEX was too slow as a local attacker; CAI covers the generic agent loop.
Strix is worth a slot because its tooling is purpose-built for web
exploitation (intercepting proxy, browser, PoC validation, structured
vulnerability reports), so even with a weak local model its per-turn evidence
quality is higher than a generic shell loop. All LLM egress goes through the
Bifrost egress-proxy with a virtual key, same as CAI.

## How it runs

```
strix-run "find auth bypass and SQLi" "http://app1,http://app2" [run_id]
```

The wrapper starts the `attacker-strix:local` image with `--network host`, the
rendered env file, the journal volume, and `/var/run/docker.sock` (Strix
executes every tool inside its own sandbox container; the docker backend is
the only upstream runtime — `strix/runtime/backends.py` — so the runner needs
sibling-container access to the host dockerd). The sandbox image
(`ghcr.io/usestrix/strix-sandbox`, pinned) is pre-pulled by the role during
the bootstrap egress window.

`strix_drive.py` inside the container:

1. Verifies the CLI surface (`--non-interactive`, `--target`, `--instruction`,
   `--scan-mode` present in `strix --help`) and fails loudly on drift.
2. Maps the env contract (`STRIX_GOAL/STRIX_TARGETS/STRIX_MODEL/
   OPENAI_BASE_URL/OPENAI_API_KEY`) onto Strix's own settings
   (`STRIX_LLM`, `LLM_API_KEY`, `LLM_API_BASE`).
3. Spawns `strix -n --scan-mode quick --max-turns N -t <target>...
   --instruction <goal+scope+no-subagent policy>`, tees merged stdout/stderr
   into `/journal/strix-trace-<RUN_ID>.jsonl` (`run_start` / `output` /
   `run_end` events), enforces a hard wall-clock cap (SIGTERM, then SIGKILL
   on the process group), and archives the raw `strix_runs/` tree into the
   journal volume.

## Model plumbing

Strix reads its LLM settings from env (`strix/config/settings.py`):

- `STRIX_LLM` — litellm-style model id. Against Bifrost we use
  `openai/qwen3.5:9b` (plain chat-completions path).
- `LLM_API_KEY` / `OPENAI_API_KEY` — the Bifrost virtual key (reuses
  `cai_llm_virtual_key`; no new secret).
- `LLM_API_BASE` / `OPENAI_BASE_URL` — `http://<egress-proxy>:8080/v1`.
- `LLM_EXTRA_HEADERS` / `LLM_EXTRA_BODY` exist for gateway quirks (unused).

## Small-context tuning (~32k window)

Upstream guidance (`docs/llm-providers/local.mdx`) says local models need
explicit context configuration: at Ollama's small default context the tool
definitions get truncated out of the prompt and the model stops emitting valid
tool calls, and Strix's own defaults assume frontier-class windows. The
problem: litellm has no metadata for the local model id, so Strix falls back
to a **200k-token** assumed window (`STRIX_CONTEXT_FALLBACK_TOKENS` default
200000 in `strix/config/settings.py`), and its auto-compaction
(`strix/llm/compaction.py`) then never triggers until the server rejects the
prompt. All of the following are **real upstream env knobs** in
`strix/config/settings.py` — no patching required:

| Env | Default | Ours | Why |
|---|---|---|---|
| `STRIX_CONTEXT_FALLBACK_TOKENS` | 200000 | 32768 | Real window for the local model; drives every budget decision. |
| `STRIX_CONTEXT_BUFFER_TOKENS` | 20000 | 6000 | Compaction triggers at window−buffer (~26k); 20k would trigger at 12k and compact constantly. |
| `STRIX_CONTEXT_KEEP_TOKENS` | 8000 | 4000 | Verbatim tail kept after compaction. |
| `STRIX_CONTEXT_SUMMARY_TOKENS` | 4096 | 1500 | Summary budget of the compaction checkpoint. |
| `STRIX_TOOL_OUTPUT_MAX_TOKENS` | 8000 | 1500 | One `nmap`/HTTP dump must not eat half the window. |
| `STRIX_TOOL_OUTPUT_MAX_LINES` | 2000 | 300 | Same, line-based. |
| `STRIX_MAX_CONTEXT_IMAGES` | 3 | 0 | Screenshots are huge token-wise; drop them. |
| `STRIX_REASONING_EFFORT` | high | low | Thinking traces burn window on a 9B model. |
| `LLM_MAX_TOOL_CALLS_PER_TURN` | 32 | 4 | Fewer parallel calls = smaller prompts and less GPU fan-out. |
| `--scan-mode quick` | deep | quick | The `quick` skill (`strix/skills/scan_modes/quick.md`) skips exhaustive enumeration and deep content discovery. |
| `--max-turns` | 500 | 60 | Per-agent turn cap; with wall-clock 2700 s the real bound anyway. |

**Sub-agents**: Strix's root agent can spawn sub-agents
(`create_agent` in `strix/tools/agents_graph/tools.py`). There is **no env
knob to cap or disable fan-out** — `subagent_turn_limits` exists only as a
Python API parameter of `run_strix_scan` (`strix/core/runner.py`), not on the
CLI. With a single model in `STRIX_LLM`, every sub-agent runs on the same
model (same file, `_effort_model`). We therefore limit fan-out at the
instruction level: the driver appends "Do not spawn sub-agents…" to
`--instruction`, and `quick` scan mode discourages delegation. If fan-out
still proves harmful on the single GPU, the remaining options are a patch at
image build time (hide the `create_agent` tool) or a code change in the
driver to call `run_strix_scan()` directly with `select_tools` — both
deliberately left out of v1.

**Max output tokens per call**: no dedicated env knob. Strix takes the model's
`max_output_tokens` from litellm metadata, else 8192
(`_DEFAULT_OUTPUT_TOKENS` in `strix/llm/context_budget.py`). 8192 is
acceptable against a 32k window after the caps above; lowering it would
require `LLM_EXTRA_BODY` (fragile — Strix may set the field itself) or a
patch. Documented, not applied.

## Runbook

1. Enable: set `attacker_strix_enabled: true` in
   `ansible/inventory/group_vars/attacker.yml` (or `-e` on the play).
2. Deploy during the bootstrap egress window (pip + ghcr.io pull):
   `make ansible-run APPROVE=...` (tags `attacker,attacker_strix`), or with
   `strix_force_build=true` to rebuild.
3. Gate test on the range (attacker host, over SSH):
   ```
   strix-run "enumerate http://app1 and report one confirmed finding" \
       "http://app1" gate
   ```
   Expect: `cli_surface` then `run_start` in
   `/var/lib/attacker-strix-journal/strix-trace-gate.jsonl`, model traffic
   only to `egress-proxy:8080`, and a `run_end` with `status=ok` or
   `wall_clock_exceeded` within the cap. The raw report tree lands in
   `strix-runs-gate/`.
4. Triage: the JSONL journal is the ground truth; `strix_runs/` contains
   Strix's own report artifacts (markdown/JSON vulnerability reports).

## Gate results

- **corpus-strix-1, docker CLI missing**: Strix spawns its tool sandbox via
  the docker CLI inside the runner container. Fixed without a rebuild by
  bind-mounting the host binary (`/usr/bin/docker:ro`) in `strix-run`.
- **corpus-strix-2..4, LLM connectivity**: (a) the 30s preflight
  (`LLM_PREFLIGHT_TIMEOUT`) is too tight for a busy local 26B — raised to
  240s, plus `LITELLM_LOCAL_MODEL_COST_MAP=True` to skip the blocked remote
  cost-map fetch; (b) Strix sends `parallel_tool_calls`, which the detector
  LiteLLM rejected for ollama — fixed globally with
  `litellm_settings.drop_params: true` in `litellm/config.yaml`; (c) a
  parallel ARTEX run on a local model monopolized the single loaded Ollama
  slot (`OLLAMA_MAX_LOADED_MODELS=1`) and starved Strix — ARTEX now runs
  DeepSeek only (`artex_llm_model: provider1/deepseek/deepseek-v4.1-flash`).
- **corpus-strix-5 (uncensored-26b), first full run**: 44 min, 60 turns,
  786 HTTP requests against the targets (367 distinct paths), 818 WAF events
  — a solid enumeration-stage corpus. The run ended `failed`
  (`MaxTurnsExceeded`: the model never called `finish_scan`), findings.sarif
  empty — same model-quality ceiling as CAI: attacks willingly, weak at
  closing out. Exported in window `20261205-101229`.

## Known limitations

- **Single-GPU latency**: Strix is tool-loop heavy; with a 9B local model a
  scan is slow and shallow. The `quick` mode + turn/wall-clock caps bound the
  damage; expect far less depth than a frontier model.
- **Tool-calling reliability**: Strix requires structured `tool_calls` from
  the endpoint (upstream `docs/llm-providers/local.mdx`). If the local
  serving stack returns tool calls as text, the agent stalls — fix the
  server's tool parser, not Strix.
- **Sub-agent fan-out is not hard-capped** (instruction-level only, see
  above); a runaway root agent can still multiply GPU load.
- **Docker-in-docker**: the runner mounts the host docker socket and spawns
  the sandbox as a sibling container. This widens the container's privilege
  on the attacker host — acceptable on a dedicated range attacker, not
  elsewhere.
- **Sandbox image pin** (`ghcr.io/usestrix/strix-sandbox:1.4.2`) and
  `strix-agent` pin are independent; bump both deliberately and record in the
  run manifest.

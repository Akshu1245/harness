# Third-party interoperability notices

OpenLoop v0.2 contains original compatibility adapters and does not vendor the source code of
Agent Zero, Hermes Agent, OpenClaw or VoltAgent.

The following upstream projects are interoperability targets and architectural references:

- Agent Zero — <https://github.com/agent0ai/agent-zero>
- Hermes Agent — <https://github.com/NousResearch/hermes-agent>
- OpenClaw — <https://github.com/openclaw/openclaw>
- VoltAgent — <https://github.com/VoltAgent/voltagent>
- Model Context Protocol — <https://modelcontextprotocol.io/>
- A2A Protocol — <https://a2a-protocol.org/>

Each upstream project remains subject to its own current license and trademark terms. A link or
adapter does not imply endorsement, affiliation or transfer of license rights. Check the
upstream revision you actually install before redistributing upstream code or assets.

OpenLoop itself is MIT licensed; see `LICENSE`.

## tau2-bench (benchmarks/tau2_outcome)
`benchmarks/tau2_outcome/specs/` and `judge_labels.jsonl` hold task ids and values derived from
tau2-bench (<https://github.com/sierra-research/tau2-bench>), MIT License, Copyright (c) 2025 Sierra
Research. The benchmark data itself is not vendored; `fetch.sh` downloads it with its LICENSE.

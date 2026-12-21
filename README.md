# GRC Automator

A Python-based Governance, Risk & Compliance toolkit that maps controls across multiple security frameworks, performs gap analysis, runs third-party security assessments, and provides an AI-powered GRC assistant.

## Why This Exists

Senior GRC professionals juggle multiple frameworks (ISO 27001, NIST CSF, BNM RMiT, CIS Controls) with overlapping but differently-worded controls. This tool:

- **Maps controls** across frameworks so you assess once and report many
- **Scores risk** using a structured methodology (likelihood × impact)
- **Runs TPSA workflows** for vendor assessments with configurable questionnaires
- **Answers GRC questions** via a local LLM (no data leaves your machine)

## Features

| Module | Description |
|--------|-------------|
| `frameworks` | Control definitions for ISO 27001:2022, NIST CSF 2.0, BNM RMiT, CIS Controls v8 |
| `gap_analyzer` | Compare current state against any framework, output gap report |
| `risk_scorer` | Inherent/residual risk calculation with configurable matrices |
| `tpsa` | Third-party security assessment workflow with vendor scoring |
| `ai_assistant` | Local LLM integration for policy drafting, control explanations, Q&A |

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Initialize the database
python -m src.cli init-db

# List available frameworks
python -m src.cli list-frameworks

# Run a gap analysis against ISO 27001 (example input included)
python -m src.cli gap-analysis --framework iso27001 --input data/example_control_states.yaml

# Score a risk (likelihood x impact, each 1-5); add residual values to compare control effect
python -m src.cli risk --likelihood 4 --impact 5 --residual-likelihood 2 --residual-impact 3

# Suggest cross-framework mappings for one control
python -m src.cli map A.8.5

# Score a vendor's third-party security assessment responses
python -m src.cli tpsa --vendor "Acme Cloud Sdn Bhd" --answers data/example_tpsa_answers.yaml

# Start the AI assistant (requires Basalt running on localhost:18081)
python -m src.cli ask "What are the key differences between NIST CSF and ISO 27001?"
```

## Architecture

```
grc-automator/
├── config/settings.yaml       # Configuration (DB path, API endpoints, risk weights)
├── frameworks/                # YAML control definitions per framework
├── src/
│   ├── cli.py                 # CLI entry point
│   ├── models/                # Data models (Control, Assessment, Vendor)
│   ├── engines/               # Core logic (gap analysis, risk scoring, TPSA)
│   ├── ai/                    # LLM integration (Basalt client, assistant)
│   └── utils/                 # Report generation, export utilities
├── data/                      # SQLite database + assessment outputs
└── tests/                     # Unit tests
```

## Framework Coverage

| Framework | Coverage | Source |
|-----------|----------|--------|
| ISO 27001:2022 | 93 Annex A controls (4 themes) | ISO/IEC 27001:2022 |
| NIST CSF 2.0 | 106 subcategories across 6 functions, 22 categories | NIST Cybersecurity Framework 2.0 |
| BNM RMiT | 121 clauses across 11 sections (111 mandatory, 10 guidance) | Bank Negara Malaysia RMiT (BNM/RH/PD 028-98) |
| CIS Controls v8 | 153 safeguards across 18 controls | Center for Internet Security |

All catalogs were verified against authoritative sources before use; each YAML file
carries its publisher, version and verification date in the header.

## AI Assistant

The AI assistant connects to a local LLM via the OpenAI-compatible API (e.g., Basalt-Ampere running Qwen4). It can:

- Explain any control in plain language
- Draft policy documents aligned to specific frameworks
- Compare controls across frameworks
- Generate audit preparation checklists

**Privacy:** All AI processing happens locally. No data is sent to external APIs.

## Configuration

Edit `config/settings.yaml`:

```yaml
database:
  path: data/grc.db

basalt_api:
  host: 127.0.0.1
  port: 18081
  model: qwen4-35b

risk_matrix:
  likelihood_scale: [1, 2, 3, 4, 5]
  impact_scale: [1, 2, 3, 4, 5]
```

## License

MIT — use it, modify it, share it.
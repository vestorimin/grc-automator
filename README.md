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
| `web` | Dashboard + JSON API: assessments, gap/maturity visualizations, risk register, TPSA, AI chat |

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

# Start the web dashboard, then open http://localhost:8090
python -m src.cli serve
```

## Architecture

```
grc-automator/
├── config/settings.yaml       # Configuration (DB path, API endpoints, risk weights)
├── frameworks/                # YAML control definitions per framework
├── crosswalks/                # Curated hand-verified mappings between frameworks
├── src/
│   ├── cli.py                 # CLI entry point
│   ├── models/                # Data models (Control, Assessment, Vendor)
│   ├── engines/               # Core logic (gap analysis, risk scoring, TPSA, maturity)
│   ├── ai/                    # LLM integration (Basalt client, assistant)
│   ├── web/                   # FastAPI backend + single-page dashboard frontend
│   └── utils/                 # Report generation, export utilities
├── data/                      # SQLite database + assessment outputs
├── docker/                    # Container entrypoint
├── Dockerfile                 # Web dashboard image (python:3.12-slim, non-root)
├── docker-compose.yml         # Single-service deployment (TrueNAS-friendly)
└── tests/                     # Unit tests + API smoke tests
```

## Framework Coverage

| Framework | Coverage | Source |
|-----------|----------|--------|
| ISO 27001:2022 | 93 Annex A controls (4 themes) | ISO/IEC 27001:2022 |
| NIST CSF 2.0 | 106 subcategories across 6 functions, 22 categories | NIST Cybersecurity Framework 2.0 |
| BNM RMiT | 121 clauses across 11 sections (111 mandatory, 10 guidance) | Bank Negara Malaysia RMiT (BNM/RH/PD 028-98) |
| CIS Controls v8 | 153 safeguards across 18 controls | Center for Internet Security |
| ISO/IEC 42001:2023 | 30 management-system clauses + 38 Annex A controls (10 objective groups) | ISO/IEC 42001:2023 |
| NIST AI RMF 1.0 | 72 subcategories across 4 functions, 19 categories | NIST AI Risk Management Framework 1.0 |
| NIST GenAI Profile | 212 actions across 49 subcategories (Generative AI and AI-enabled systems) | NIST Generative AI Profile companion to the AI RMF |

All catalogs were verified against authoritative sources before use; each YAML file
carries its publisher, version and verification date in the header.

## AI Assistant

The AI assistant connects to a local LLM via the OpenAI-compatible API (e.g., Basalt-Ampere running Qwen4). It can:

- Explain any control in plain language
- Draft policy documents aligned to specific frameworks
- Compare controls across frameworks
- Generate audit preparation checklists

**Privacy:** All AI processing happens locally. No data is sent to external APIs.

## Web Dashboard

`python -m src.cli serve` starts a FastAPI backend plus a single-page frontend
(no build step, no external CDNs — Chart.js is vendored, so it works fully
offline on a LAN). Default address: **http://localhost:8090**.

What you can do in the browser:

- **Pick a standard** (ISO 27001:2022, NIST CSF 2.0, BNM RMiT, CIS Controls v8)
  and browse/search its controls; mark each one implemented / partial / planned /
  not implemented with evidence notes.
- **Run multiple named assessments** — each is an independent workspace stored in
  SQLite, so you can track ISO now and RMiT later without mixing data.
- **See compliance at a glance**: coverage donut, per-group gap bars, maturity
  radar (current vs target level, 0–5 scale) with drill-down, plus a unified
  cross-framework theme view (clearly labelled as heuristic, not an authoritative
  crosswalk).
- **Coverage ripple & curated crosswalk**: declaring a control surfaces the
  requirements it also addresses in other frameworks — standard-sanctioned
  references within a catalog, plus hand-curated pairings (e.g. BNM RMiT ↔ ISO
  27001) with an original rationale and an explicit candidate/verified status, so
  SME-reviewed mappings are never confused with drafts.
- **Risk register** with inherent/residual scoring and band movement.
- **TPSA workflow**: vendors, the 15-question questionnaire, weighted scoring and
  a markdown report export.
- **AI chat** against your local Basalt model; if Basalt is unreachable the app
  says so plainly instead of failing silently.

"Load example" buttons pre-fill an ISO 27001 assessment and TPSA answers so you
can see every visualization working in two clicks.

## Screenshots

| Dashboard | Assessments |
| --- | --- |
| ![Dashboard](docs/screenshots/dashboard.png) | ![Assessments](docs/screenshots/assessments.png) |

KPIs, coverage donut, per-group gap bars and the maturity radar (current vs
target) on the dashboard; named assessment workspaces below it.

| Frameworks | Risk register |
| --- | --- |
| ![Frameworks](docs/screenshots/frameworks.png) | ![Risk register](docs/screenshots/risk.png) |

Searchable framework catalog with per-control counts; risk register with a
5x5 likelihood/impact heatmap and inherent-to-residual band movement.

| TPSA workflow | AI assistant |
| --- | --- |
| ![TPSA](docs/screenshots/tpsa.png) | ![AI assistant](docs/screenshots/chat.png) |

Vendor third-party assessments with the 15-question questionnaire and weighted
scoring; the chat tab shows a clear offline chip when Basalt is unreachable.

Assessment detail views are deep-linkable (`/#assessment/<id>`), e.g.:

![Assessment detail](docs/screenshots/assessment-detail.png)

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

Every deployment-relevant setting can be overridden with environment variables —
no file edits needed when moving between machines:

| Variable | Overrides | Default |
|----------|-----------|---------|
| `GRC_DB_PATH` | SQLite database location | `data/grc.db` |
| `GRC_BASALT_HOST` / `GRC_BASALT_PORT` | Local LLM endpoint | `127.0.0.1:18081` |
| `GRC_WEB_HOST` / `GRC_WEB_PORT` | Dashboard bind address | `0.0.0.0:8090` |

## Deployment on TrueNAS (Docker Compose)

The repo ships a `Dockerfile` and `docker-compose.yml` for running the dashboard
as a single container on a NAS (tested target: TrueNAS SCALE on a UGREEN unit).

### What privileges does it need?

**None beyond ordinary container rights.** The app only reads its own files,
writes SQLite into one mounted directory, and listens on one TCP port — no
`NET_ADMIN`, no `privileged: true`, no host devices, no Docker socket. It runs
as an unprivileged user (UID 1000) inside the image.

The one thing to avoid: running **Tailscale as a sidecar container** next to the
app. That variant needs `NET_ADMIN` plus `/dev/net/tun`, which is exactly the
kind of privilege escalation you don't want for a dashboard. TrueNAS SCALE has a
**native Tailscale app** in its catalog that handles the mesh at the system
level — use that instead, and the GRC container stays privilege-free.

### Steps

1. **Create a dataset** for persistent data, e.g. `tank/grc-automator`
   (Storage → Create Dataset). An empty directory is fine: the container seeds
   its template files and creates the database on first start.
2. **Make it writable by UID 1000** (the container's non-root user):
   ```bash
   sudo chown 1000:1000 /mnt/tank/grc-automator
   ```
3. **Get the repo onto the NAS** (`git clone` over SSH, or upload the zip).
4. **Edit `docker-compose.yml`**: set the volume path to your dataset. If
   Basalt runs on another machine (e.g. your PC), create a `.env` file next to
   the compose file containing `GRC_BASALT_HOST=<that machine's LAN or Tailscale
   IP>`; without it the app runs fine with AI Chat showing as offline.
5. **Start it** — either from an SSH shell:
   ```bash
   cd /mnt/tank/grc-automator-src && docker compose up -d --build
   ```
   or in the TrueNAS UI (Apps → your compose project, depending on SCALE
   version), then check the container shows *healthy*.
6. **Access it**:
   - LAN: `http://<nas-lan-ip>:8090`
   - Anywhere: install the TrueNAS **Tailscale** app, join your tailnet, then
     `http://<nas-tailscale-ip>:8090`. No port forwarding, nothing exposed to
     the internet — the dashboard is only reachable from your devices.

### Upgrades and backups

- **Upgrade:** `git pull`, then `docker compose up -d --build`. Your database
  lives on the host dataset, so it survives rebuilds untouched.
- **Backup:** copy the dataset directory (one SQLite file + a few YAML files).

## License

MIT — use it, modify it, share it.
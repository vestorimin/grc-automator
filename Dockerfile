# GRC Automator — web dashboard image.
# Build context = repo root (docker compose up -d --build, or: docker build -t grc-automator .)
#
# Runs as non-root (UID 1000). The mounted /app/data directory must be
# writable by that UID — see the deployment notes in README.md.
FROM python:3.12-slim

WORKDIR /app

# Dependencies first so routine code changes don't invalidate the pip layer.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Application code and read-only assets.
COPY src ./src
COPY frameworks ./frameworks
COPY crosswalks ./crosswalks
COPY config ./config

# Template data files are kept aside in /app/templates: a bind mount over
# /app/data hides the image's own contents, so the entrypoint seeds them into
# the mounted volume on first start (existing files are never overwritten).
# demo-seed reads the rmit/pdpa example files too, so they must be seeded as
# well — otherwise `demo-seed` inside the container fails on a missing input.
COPY data/default_tpsa_questions.yaml \
     data/example_control_states.yaml \
     data/example_rmit_states.yaml \
     data/example_pdpa_states.yaml \
     data/example_tpsa_answers.yaml \
     ./templates/

COPY docker/entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh \
    && chmod +x /entrypoint.sh \
    && useradd --create-home --uid 1000 grc \
    && mkdir -p /app/data \
    && chown -R grc:grc /app

USER grc
EXPOSE 8090

ENTRYPOINT ["/entrypoint.sh"]
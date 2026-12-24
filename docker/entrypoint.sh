#!/bin/sh
# Seed template YAML files into the data volume on start. A bind mount over
# /app/data hides the image's own contents, so templates live in /app/templates
# and are copied across when missing. Existing files are never overwritten,
# so user edits survive restarts and image rebuilds.
set -e

mkdir -p /app/data/reports
for f in default_tpsa_questions.yaml example_control_states.yaml \
         example_rmit_states.yaml example_pdpa_states.yaml example_tpsa_answers.yaml; do
    if [ ! -f "/app/data/$f" ]; then
        cp "/app/templates/$f" "/app/data/$f"
    fi
done

# Host/port come from config/settings.yaml (web: section), overridable via
# GRC_WEB_HOST / GRC_WEB_PORT environment variables.
exec python -m src.cli serve
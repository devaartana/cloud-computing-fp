#!/usr/bin/env bash
# ci-setup.sh - the first step of every pipeline job: the tools (in ~/paas-ci on the runner, kept
# between runs) and the SSH key of the PaaS VM (from the repository secret PAAS_SSH_KEY).
set -euo pipefail
# never act as an Ansible inventory script
[ "${1:-}" != "--list" ] && [ "${1:-}" != "--host" ] || { echo '{}'; exit 0; }
cd "$(dirname "$0")"

[ -n "${VDC_API:-}" ] || { echo "::error::set the repository variable VDC_API"; exit 1; }
[ -n "${VDC_USER:-}" ] && [ -n "${VDC_PASS:-}" ] || { echo "::error::set the repository secrets VDC_USER and VDC_PASS"; exit 1; }
[ -n "${PAAS_SSH_KEY:-}" ] || { echo "::error::set the repository secret PAAS_SSH_KEY (the private key iac/.secrets/id_paas)"; exit 1; }

venv=${PAAS_CI_VENV:-$HOME/paas-ci}
[ -x "$venv/bin/ansible-playbook" ] || python3 -m venv "$venv"
"$venv/bin/pip" install --quiet --requirement requirements.txt
"$venv/bin/ansible-galaxy" collection install --requirements-file requirements.yml >/dev/null
echo "$venv/bin" >>"$GITHUB_PATH"

mkdir -p .secrets && chmod 700 .secrets
printf '%s\n' "$PAAS_SSH_KEY" >.secrets/id_paas
chmod 600 .secrets/id_paas
ssh-keygen -y -f .secrets/id_paas >.secrets/id_paas.pub
echo "tenant user $VDC_USER, API $VDC_API"

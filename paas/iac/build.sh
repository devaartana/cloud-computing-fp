#!/usr/bin/env bash
# build.sh - the one command that builds the PaaS from an empty tenant. It only runs the
# declarative tools, so a second run changes nothing.
#   export VDC_API=http://<lab-pc>:36100 VDC_USER=... VDC_PASS=...
#   ./build.sh
set -euo pipefail
# never act as an Ansible inventory script (that would run Ansible inside Ansible, without end)
[ "${1:-}" != "--list" ] && [ "${1:-}" != "--host" ] || { echo '{}'; exit 0; }
cd "$(dirname "$0")"

[ -f .secrets/id_paas ] || { mkdir -p .secrets && chmod 700 .secrets && ssh-keygen -q -t ed25519 -N "" -C paas-iac -f .secrets/id_paas; }

ansible-playbook lost-vms.yml      # a PaaS VM whose laptop is gone: deleted, so the next two make it again
python3 vdc.py apply -y -f tenant.yaml
ansible-playbook site.yml
ansible-playbook smoke.yml

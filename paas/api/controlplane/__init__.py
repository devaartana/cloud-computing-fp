"""The PaaS control plane: an API for the paas CLI plus the loops that keep apps healthy and scaled.

It keeps no database. Everything it knows comes from the container service (containers and their
PAAS_* env vars) and the cloud API (campus ports), called with the caller's own tenant token.
"""

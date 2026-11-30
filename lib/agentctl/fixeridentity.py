# agentctl, part `fixeridentity`: the environment variables that name a fixer -- an agent's name, its red, its record, its claim and lease secrets -- which a session agentctl starts must not inherit from its starter
# A real module (lib/agentctl/__init__.py MODULES): its own imports, the standard library's and MODULES' only.

FIXER_IDENTITY_ENV = ("AGENTCTL_AGENT_NAME", "AGENTCTL_RED_FIXER", "AGENTCTL_FIXER_RECORD", "AGENTCTL_CLAIM_PID",
                      "AGENTCTL_LEASE_SECRET", "AGENTCTL_LEASE_SECRETS")

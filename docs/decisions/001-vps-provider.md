# Decision 001: VPS provider

Status: accepted (Lab 1)

## Context

The lab needs one small server to run Chatwoot (Rails, Sidekiq, Postgres, Redis) now, and later an AI agent, n8n and observability. Requirements: at least 4 GB RAM (8 GB preferred), Docker support, monthly billing with no large upfront payment, budget of about EUR 10-15 per month.

## Options considered

| Option | Outcome |
|---|---|
| Hetzner | Original plan and good value, but account signup and verification did not complete |
| Contabo | Considered, not chosen |
| OVHcloud | Signup and identity verification problems |
| DigitalOcean | Too expensive for 4 GB of RAM |
| Namecheap VPS | Considered, not chosen |
| Hostinger KVM 2, 24-month plan | Cheapest per month, rejected because of the large upfront cost |
| **Hostinger KVM 2, monthly** | **Chosen** |

## Decision

Hostinger KVM 2 on monthly billing: 2 vCPU, 8 GB RAM, 100 GB NVMe, Ubuntu 24.04, UK datacenter, about EUR 11 per month.

## Consequences

- Fits the budget and leaves headroom for later labs
- No long commitment; the server can be moved if needed
- Higher monthly price than the 24-month plan, accepted in exchange for flexibility
- UK datacenter: acceptable for a lab, worth revisiting for production data residency
- The setup is provider-agnostic (plain Ubuntu plus Docker), so migrating is a restore of the backup plus a DNS change

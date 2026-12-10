# Monthly cost against the EUR 15 ceiling

API data: synthetic (seed 9, 150 conversations), 14 days, 150 conversations (10.7 per day). Exchange rate used: 1 USD = 0.86 EUR.

| Item | EUR per month |
|---|---|
| VPS, Hostinger KVM 2 (monthly billing, R$ 70.99) | 11.00 |
| Domain hefstai.com (annual fee spread over 12 months, approximate) | 1.00 |
| Cloudflare Free, Chatwoot community edition, Langfuse Cloud free tier, local embeddings | 0.00 |
| Model API at the observed volume (USD 0.4983 over 14 days, projected to 30) | 0.92 |
| **Total** | **12.92** (within the EUR 15 ceiling) |

API cost per conversation: EUR 0.00286. At that rate the ceiling allows about **1050 conversations a month** before the API pushes the total past EUR 15.

Worst case: the Anthropic Console stops all API spend at USD 5 a month (the agent's USD 0.50 daily cap alone would allow more), so the most this setup can cost is EUR 16.30 a month (above the ceiling: lower the Console limit to keep the worst case under it).

## One-off paid evaluation runs

| Run | USD |
|---|---|
| Lab 2 evaluation, 70 cases (docs/lab-02-evaluation.md) | 0.0095 |
| Lab 3 triage, dev and test runs, Haiku and Sonnet (docs/lab-03-evaluation.md) | 0.3766 |
| Lab 5 evaluation with the real models (docs/lab-05-evaluation.md) | 0.1700 |
| Lab 8 AI QA, all paid runs (docs/lab-08-ai-qa.md) | 0.9000 |
| **Total so far** | **1.4561** |


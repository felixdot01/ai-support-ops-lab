# Monthly cost against the EUR 15 ceiling

API data: synthetic (seed 9, 150 conversations), 14 days, 150 conversations (10.7 per day). Exchange rate used: 1 USD = 0.86 EUR.

| Item | EUR per month |
|---|---|
| VPS, Hostinger KVM 2 (monthly billing, R$ 70.99) | 11.00 |
| Domain hefstai.com (annual fee spread over 12 months, approximate) | 1.00 |
| Cloudflare Free, Chatwoot community edition, local embeddings | 0.00 |
| Langfuse Cloud traces (Hobby plan, free at this volume) | 0.00 |
| Model API at the observed volume (USD 0.4983 over 14 days, projected to 30) | 0.92 |
| **Total** | **12.92** (within the EUR 15 ceiling) |

API cost per conversation: EUR 0.00286. At that rate the ceiling allows about **1050 conversations a month** before the API pushes the total past EUR 15.

Worst case: the Anthropic Console stops all API spend at USD 5 a month (the agent's USD 0.50 daily cap alone would allow more), so the most this setup can cost is EUR 16.30 a month (above the ceiling: lower the Console limit to keep the worst case under it).

## If it ran live: cost per item

Monthly cost at three volumes, with this data's mix of messages per conversation and answers, the measured unit costs (triage USD 0.00016 a message; the Sonnet check about 89% of an answer) and Langfuse's current plans (Hobby free up to 50k units; Core USD 29 with 100k, then USD 8 per 100k). EUR per month.

| Item | 10 conv./day | 100 conv./day | 1000 conv./day |
|---|---|---|---|
| Triage, Haiku 5.5 | 0.05 | 0.49 | 4.93 |
| Answer, Haiku 5.5 | 0.09 | 0.89 | 8.89 |
| Fact check, Sonnet 5.5 | 0.72 | 7.19 | 71.90 |
| Langfuse Cloud traces | 0.00 | 0.00 | 45.15 |
| VPS, Hostinger KVM 2 (monthly billing, R$ 70.99) | 11.00 | 11.00 | 11.00 |
| Domain hefstai.com (annual fee spread over 12 months, approximate) | 1.00 | 1.00 | 1.00 |
| Cloudflare Free, Chatwoot community edition, local embeddings | 0.00 | 0.00 | 0.00 |
| **Total** | **12.86** | **20.57** | **142.86** |
| Within EUR 15? | yes | no | no |
| Langfuse units a month | 3,938 | 39,380 | 393,800 |
| API spend a day (USD) | 0.03 | 0.33 | 3.32 |

What would have to change to run live at those volumes:

- At 10 conversations a day: nothing, the current limits and free plans hold.
- At 100 conversations a day: raise the Anthropic Console limit (today USD 5 a month).
- At 1000 conversations a day: raise `DAILY_BUDGET_USD` above USD 3.32 (today USD 0.50, above it every message goes to a person); raise the Anthropic Console limit (today USD 5 a month); Langfuse Core plan.
- Not priced here: the people who answer handed-off conversations (the largest real cost of a support operation), an offsite backup service (today a copy on the maintainer's computer) and a bigger VPS. The KVM 2 was never load-tested, so its capacity at 1,000 conversations a day is unknown.

## One-off paid evaluation runs

| Run | USD |
|---|---|
| Lab 2 evaluation, 70 cases (docs/lab-02-evaluation.md) | 0.0095 |
| Lab 3 triage, dev and test runs, Haiku and Sonnet (docs/lab-03-evaluation.md) | 0.3766 |
| Lab 5 evaluation with the real models (docs/lab-05-evaluation.md) | 0.1700 |
| Lab 8 AI QA, all paid runs (docs/lab-08-ai-qa.md) | 0.9000 |
| **Total so far** | **1.4561** |


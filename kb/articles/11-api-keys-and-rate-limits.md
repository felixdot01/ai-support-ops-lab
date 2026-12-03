---
id: api-keys-and-rate-limits
title: API keys and rate limits
category: faq
tags: [api, api key, rate limit, 429, developers]
sensitive: false
last_reviewed: 2026-12-01
---

# API keys and rate limits

The Hefstai API lets you generate, rewrite and summarize text from your own software. It is available on the **Pro** and **Business** plans.

## Create an API key

1. Go to **Settings > Developers > API keys** (Owners and Admins only).
2. Click **Create key**, give it a name and choose an expiry date (30 days, 90 days, 1 year or never).
3. Copy the key. **It is shown only once.** If you lose it, delete it and create a new one.

Keep keys out of code repositories and client-side code. Store them in environment variables or a secrets manager.

## Rotate or revoke a key

Create a new key, update your software, then delete the old key in **Settings > Developers > API keys**. Deleted keys stop working within one minute.

If a key may have leaked, delete it immediately. You do not need to contact support first.

## Rate limits

| Plan | Requests per minute | Concurrent requests |
|---|---|---|
| Pro | 60 | 5 |
| Business | 300 | 20 |

When you go over the limit, the API returns **HTTP 429 Too Many Requests** with a `Retry-After` header that says how many seconds to wait. Use exponential backoff in your code.

API requests use the same credits as the app (see [AI credits and usage limits](03-ai-credits-and-usage-limits.md)). When credits run out, the API returns **HTTP 402 Payment Required**.

## Common API errors

| Code | Meaning |
|---|---|
| 401 | Missing, wrong or deleted API key |
| 402 | No credits left |
| 403 | Your plan does not include the API |
| 413 | Request or file too large |
| 429 | Rate limit reached |
| 500 or 503 | Problem on our side; retry later and check the status page |

The full API reference is at `hefstai.com/docs/api`.

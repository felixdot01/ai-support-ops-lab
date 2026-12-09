# Hefstai Lab knowledge base

Fictional help center for Hefstai, the imaginary AI SaaS company used in this lab. Every product name, price, policy and limit here is invented for the lab. It is the source the RAG pipeline indexes ([Lab 2](../docs/lab-02-knowledge-base-rag.md)).

## Article format

Each article is a Markdown file with YAML front matter:

```yaml
---
id: refund-policy            # stable id, used as the citation key
title: Refund policy
category: policy             # faq | policy | plans | troubleshooting
tags: [refund, billing]
sensitive: true              # topic always goes to a human (billing problems, refunds, security, account recovery, deletion)
last_reviewed: 2026-12-01
---
```

Sections use `##` headings. The chunker splits on these headings, so keep one topic per section.

Until Lab 8 the whole billing article was sensitive, so even "do you accept PayPal?" went to a person. Lab 8 moved
failed payments, unexpected charges and what only a person can do into [Billing problems](articles/21-billing-problems.md)
(sensitive) and left payment methods, invoices and VAT, which the assistant may explain, in the billing article.

## Portuguese translations

`articles/pt/` holds Brazilian Portuguese translations of the 10 articles that Portuguese tickets need most (Lab 8).
A translation adds two fields and keeps everything else of the original, including `sensitive`; the indexer refuses a
translation that breaks these rules:

```yaml
id: plans-and-pricing-pt       # always <original id>-pt
translation_of: plans-and-pricing
lang: pt
```

A translation is indexed next to its original. A citation of `plans-and-pricing-pt` counts as `plans-and-pricing` in
the evaluations. When an English article changes, update its translation in the same pull request.

## Articles

| Article | Category | Sensitive |
|---|---|---|
| [Getting started with Hefstai](articles/01-getting-started.md) | faq | false |
| [Plans and pricing](articles/02-plans-and-pricing.md) | plans | false |
| [AI credits and usage limits](articles/03-ai-credits-and-usage-limits.md) | faq | false |
| [Billing, payment methods and invoices](articles/04-billing-and-invoices.md) | policy | false |
| [Refund policy](articles/05-refund-policy.md) | policy | true |
| [Upgrading, downgrading and cancelling your plan](articles/06-change-or-cancel-plan.md) | plans | false |
| [Password reset and login methods](articles/07-password-and-login-methods.md) | faq | false |
| [Two-factor authentication and account recovery](articles/08-two-factor-authentication.md) | faq | true |
| [Team workspaces and roles](articles/09-team-workspaces-and-roles.md) | faq | false |
| [Integrations with Google Drive, Slack, Notion and Zapier](articles/10-integrations.md) | faq | false |
| [API keys and rate limits](articles/11-api-keys-and-rate-limits.md) | faq | false |
| [Data privacy, AI training and data retention](articles/12-data-privacy-and-retention.md) | policy | false |
| [Security at Hefstai](articles/13-security-overview.md) | policy | true |
| [Deleting your account and exporting your data](articles/14-account-deletion-and-data-export.md) | policy | true |
| [Troubleshooting login problems](articles/15-troubleshooting-login.md) | troubleshooting | false |
| [Improving AI output quality](articles/16-troubleshooting-ai-output-quality.md) | troubleshooting | false |
| [Fixing file upload errors](articles/17-file-upload-errors.md) | troubleshooting | false |
| [Slow or failed AI generations and service status](articles/18-slow-or-failed-generations.md) | troubleshooting | false |
| [Supported languages, browsers and devices](articles/19-supported-languages-and-browsers.md) | faq | false |
| [Contacting support, response times and complaints](articles/20-contacting-support.md) | policy | false |
| [Billing problems and help from a person](articles/21-billing-problems.md) | policy | true |

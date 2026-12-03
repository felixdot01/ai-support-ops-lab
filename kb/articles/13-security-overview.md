---
id: security-overview
title: Security at Hefstai
category: policy
tags: [security, encryption, sso, audit log, vulnerability, incident]
sensitive: true
last_reviewed: 2026-12-01
---

# Security at Hefstai

## Encryption

- In transit: TLS 1.2 or newer for all connections.
- At rest: AES-256 encryption for documents, files and backups.

## Access control

- Two-factor authentication for every user (see [Two-factor authentication](08-two-factor-authentication.md)); owners on Pro and Business can make it mandatory.
- Single sign-on (SAML) with providers such as Okta, Microsoft Entra ID and Google Workspace, on the Business plan.
- **Audit log** on the Business plan: logins, member changes, exports and integration changes, kept for 12 months.
- Hefstai staff cannot open your documents unless you give permission in a support conversation, and every access is logged.

## Certifications

Hefstai is preparing for a SOC 2 Type II audit. We do not have a SOC 2 or ISO 27001 certificate yet. Business customers can ask for our security questionnaire answers through their success manager.

## Report a vulnerability

Send details to the security team through `hefstai.com/security`. Please do not test against other customers' accounts or publish the issue before we fix it. We reply within 3 business days.

## Suspected account compromise or security incident

If you think someone accessed your account or your data without permission:

1. Change your password and turn on 2FA.
2. Delete any API keys you did not create.
3. Contact support and say it is a **security issue**. Security issues always go to a person on the support team immediately, at any plan level.

Do not share passwords, 2FA codes or API keys in the conversation.

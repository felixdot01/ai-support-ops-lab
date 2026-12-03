---
id: troubleshooting-login
title: Troubleshooting login problems
category: troubleshooting
tags: [login, cannot log in, locked, magic link, sso, cookies, email not received]
sensitive: false
last_reviewed: 2026-12-01
---

# Troubleshooting login problems

Work through the steps that match what you see.

## "Incorrect email or password"

1. Check that you are using the email address you signed up with.
2. If you signed up with Google or Microsoft, use that button instead of a password.
3. Reset your password (see [Password reset and login methods](07-password-and-login-methods.md)).

## "Account temporarily locked"

After **10 failed login attempts**, the account is locked for **15 minutes**. Wait and try again, or reset your password. Support cannot unlock the account earlier.

## I do not receive the confirmation or reset email

1. Wait 5 minutes and check spam, junk and promotions folders.
2. Search your mailbox for `hefstai.com`.
3. Ask your IT team to allow emails from `hefstai.com` if your company filters email.
4. Request a new email. Only the newest link works.

## Single sign-on (SSO) fails

SSO is configured by your company's workspace admin. Errors such as "User not assigned" or "SAML response invalid" must be fixed in your identity provider (for example Okta or Entra ID). Contact your own IT admin first.

## The page keeps loading or redirects in a loop

1. Clear cookies for `hefstai.com` or try a private window.
2. Turn off browser extensions that block cookies or scripts.
3. Check that your browser is supported (see [Supported languages and browsers](19-supported-languages-and-browsers.md)).

## Two-factor code is not accepted

Codes change every 30 seconds. Make sure the time on your phone is set automatically. If you lost your phone, see [Two-factor authentication and account recovery](08-two-factor-authentication.md).

## Still stuck?

Contact support with the email address you use, the exact error message and the time it happened. Never send your password.

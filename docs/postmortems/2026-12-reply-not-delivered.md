# Post-mortem: the bot's first reply was never delivered

A real incident, from the Lab 2 live test (December 2026), reconstructed from the [Lab 2 notes](../lab-02-agent.md#live-test-from-the-widget); exact times were not recorded. Blameless: it describes what the system allowed, not who made a mistake.

## Summary

The first message sent from the website widget after the agent went live got no reply and was not handed to a person. The agent had decided correctly and built an answer, but Chatwoot refused the call that posts it. The customer would have waited for a bot that had already given up. Found in the live test, before any real customer, and fixed during the test. The deeper gap, that a failed reply also skipped the hand-off, stayed open until Lab 7.

## Impact

- One test conversation with no reply and no hand-off. No real customers (the helpdesk only has test traffic).
- Duration: from the first widget message until the fix was deployed, within the test.

## Timeline

| When | What |
|---|---|
| Lab 2 live test | First widget message ("Quais planos vocês têm e quanto custa cada um?"). The agent log shows a decision, then `chatwoot_error` |
| Right after | No reply in the widget. An answered conversation is not handed off by design, and the failure skipped any other step, so nothing moved it to people |
| Diagnosis | Chatwoot runs with `FORCE_SSL=true`. The agent calls it on the loopback address over plain HTTP, so Chatwoot answers with a redirect to HTTPS. The client does not follow redirects (on purpose, so the bot token can never be sent to another host), so the call fails |
| Fix | The agent sends `X-Forwarded-Proto: https` on loopback calls, the same header Caddy sends for public traffic. Redirects stay off. Redeployed; the same question was answered with the right prices |

## What went well

- The log line had the error type (`chatwoot_error`) without any customer text, so it was safe to read and pointed at the right component at once.
- Not following redirects turned a possible token leak into a visible failure.
- The test was run before any real customer could hit it.

## What went wrong

- **A failed reply ended the handling.** The agent sent the reply, the note, the routing and the hand-off in one `try` block, so the first failure skipped everything after it. The conversation stayed with the bot, and Chatwoot's own fallback (moving the conversation to people) only runs when the webhook fails, not when a later API call fails.
- **Nothing retried the call.** Here a retry would not have helped (a redirect is not transient), but a Chatwoot restart or a 503 would have had the same effect.
- **The failure was only visible in the log.** Nobody watches the log; the test caught it because a person was looking at the widget.

## Root cause

The design assumed that if the agent could decide, it could deliver. Delivery to Chatwoot had no fallback of its own, and the fallback that existed (Chatwoot's, on webhook failure) did not cover this path.

## Actions

| Action | Status |
|---|---|
| Send `X-Forwarded-Proto: https` on loopback calls; never follow redirects | Done in Lab 2 |
| Isolate each Chatwoot step; when the reply fails, add a private note and hand off (`fallback: reply_failed`) | Done in Lab 7 ([fallback tests](../../agent/tests/test_fallback.py)) |
| Retry transient Chatwoot errors with backoff, without ever posting a reply twice | Done in Lab 7 ([retry tests](../../agent/tests/test_retry.py)) |
| Reproduce it locally: Chatwoot down in the incident simulator | Done in Lab 7 ([`lab-07.http`](../../incidents/lab-07.http), "Extra B") |
| Alert when `fallback` or `chatwoot_error` appears | Open: Lab 9 (events and alerts) |
| If Chatwoot is fully down, the note and the hand-off fail too; only the log knows | Accepted limitation; the alert above is the answer |

## Lessons

- Every step that talks to a person (reply, note, hand-off) needs its own failure path; one `try` around all of them hides the second failure behind the first.
- A safety feature (no redirects) that fails loudly is better than one that fails silently, as long as something catches the loud failure.

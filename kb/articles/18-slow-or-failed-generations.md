---
id: slow-or-failed-generations
title: Slow or failed AI generations and service status
category: troubleshooting
tags: [slow, failed, timeout, outage, status page, error, generation failed]
sensitive: false
last_reviewed: 2026-12-01
---

# Slow or failed AI generations and service status

## Check the status page first

Go to `status.hefstai.com`. It shows live status for the web app, AI generation, file processing, integrations and the API, and you can subscribe to email updates about incidents.

## "Generation failed" message

- A failed generation **does not use credits**.
- Wait a few seconds and click **Try again**.
- If it fails three times in a row, check the status page.

## Generations are slow

Normal generations finish in 5 to 30 seconds. Long documents and large files can take up to 2 minutes.

1. Check the status page for incidents.
2. Long instructions with many attached files are slower. Attach only the files you need.
3. Generations stop after **120 seconds**. For very long documents, generate one section at a time.

## The text stops in the middle

The output may have hit the length limit of a single generation (about 2,000 words). Click **Continue writing** to generate the next part.

## Nothing happens when I click Generate

1. Check that you have credits left in **Settings > Usage**.
2. Reload the page.
3. Turn off ad blockers and privacy extensions for `hefstai.com`; some block the connection the AI box uses.
4. Try another supported browser.

## Reporting a problem

If the status page shows no incident and the problem continues for more than 15 minutes, contact support with the time, what you were doing and a screenshot of the error. Outages that affect your whole team are treated as urgent.

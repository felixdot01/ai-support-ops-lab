# Post-mortem: the bot quoted an old price (simulated)

A **simulated** incident, run in Lab 7 with the [incident simulator](../../incidents/sim.py) (`incidents/lab-07.http`, incident 5). It did not happen in production. It was chosen for a post-mortem because, of the five Lab 7 incidents, it is the only one with no error anywhere: the system looks healthy while it gives customers wrong facts. Blameless: it describes what the process allowed.

## Summary

The Pro plan's monthly price changed from EUR 19 to EUR 21 in the help-center article. The article was merged, but the knowledge-base index was not rebuilt. The bot kept answering "The Pro plan costs EUR 19 per user per month", with a correct-looking source line, until someone ran the indexer.

## Impact (in the simulation)

- Every pricing question between the article change and the reindex got the old price. In production that would mean customers expecting EUR 19 and being charged EUR 21: complaints, refund requests and lost trust.
- No hand-off, no error, no alert. The answer passed every check the agent has: the article was retrieved, the answer cited it, and (in the graph flow) the groundedness check would also pass, because the answer matches the indexed text. It is grounded in stale data.

## Timeline

| Step | What |
|---|---|
| 1 | The article is changed (`POST /lab/kb/edit`, standing for a merged pull request and a `git pull` on the server) |
| 2 | A customer asks "How much does the Pro plan cost?"; the bot answers EUR 19 and cites "Plans and pricing" |
| 3 | Diagnosis: `hefstai_rag.ingest --check` (`GET /lab/kb/check` in the simulator) reports `changed: plans-and-pricing` and exits 1 |
| 4 | Fix: `hefstai_rag.ingest` re-embeds the changed article only |
| 5 | The same question is answered with EUR 21 |

## What went well

- The indexer already stored a hash per article, so detecting the drift needed no new data, only a comparison ([`ingest --check`](../../rag/hefstai_rag/ingest.py), added in Lab 7).
- The fix is fast and incremental: one article re-embedded, no downtime.

## What went wrong

- **Two sources of truth with a manual step between them.** The article in Git is the truth; the index is a copy; only a person running a command keeps them in sync. The runbook said "after editing an article: pull, then run `ingest`", which is easy to forget.
- **Every quality check compares the answer with the index, not with Git.** Groundedness, citations and the evaluation set all trust the index.
- **No signal.** Nothing logs, alerts or fails when the index is behind.

## Root cause

The deploy process for articles had no step that proves the index matches the articles, and the system had no way to tell.

## Actions

| Action | Status |
|---|---|
| `hefstai_rag.ingest --check`: exits 1 and names the articles when the index is behind | Done in Lab 7 (tests with and without a database) |
| Runbook: run `--check` after every pull that touches `kb/articles`, and before an evaluation | Done in Lab 7 ([runbook](../runbook.md#knowledge-base-and-rag-lab-2)) |
| Run `--check` on a schedule on the server, and alert when it fails | Open: Lab 9 (alerts) |
| Run the indexer automatically after a pull that changes articles | Open: considered; a cron job of `ingest` would also work, but needs the 3 GB indexer container to start for every check, so the cheap `--check` comes first |

## Lessons

- A check that compares an answer with its own source cannot find a stale source. Freshness needs its own check against the real source of truth.
- The incidents that throw no errors are the ones to practise: a 401 or a timeout announces itself, an outdated fact does not.

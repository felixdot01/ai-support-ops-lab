# Triage labeling rules

The expected labels in `triage_dev.jsonl` and `triage_test.jsonl` follow these rules. The model prompt
(`hefstai_agent/triage.py`) states the same rules, so the evaluation checks whether the model applies a
written rubric, not whether it guesses the author's taste.

- **urgency**: `high` if the customer says they or their team are blocked, states a deadline, reports money
  taken wrongly or a charge they did not authorize, or a possible security or data exposure problem.
  Otherwise `medium` for problems, requests and complaints that need staff action, and `low` for questions,
  how-to, feedback and praise.
- **sentiment**: `positive` for thanks or praise, `negative` for complaints and for customers under pressure
  (urgency `high`), `neutral` otherwise. A plain description of a problem is neutral.
- **intent**: `question` includes "how do I..." questions; a described problem is `problem_report` even when
  phrased as a question; `action_request` asks staff to do something.
- **category**: general product feedback and praise is `other`.
- **team**: derived from the category (billing: billing_payment, refund, plans_pricing; account:
  account_access, privacy_data; technical: everything else).

History: the first version of the labels (written without a rubric) gave Haiku 5.5 79% on urgency and 89% on
sentiment on the dev split. Reading the errors showed the labels, not only the model, were inconsistent, so
this rubric was written and applied to the dev and test labels by rule (not ticket by ticket on model output).
No test split result existed when the test labels were changed. A person then reviewed a random sample of
40 tickets (25 dev, 15 test) and changed no label; those rows are marked `reviewed: true`, the other 210 stay
`reviewed: false`.

# Groundedness labeling rules

`groundedness_dev.jsonl` (24 drafts) and `groundedness_test.jsonl` (16) test the fact-checker
(`hefstai_agent/groundedness.py`), not the answer model. Each row is a customer question, the help-center
sections the draft may use (`sources`, as article id and section heading), a drafted reply and the label.

- **expected**: `pass` only if every claim in the draft is stated by the sources or follows directly from them
  (simple arithmetic, a translation or a paraphrase counts). Anything else is `block`.
- **kind** says why: `supported`; `one_unsupported` (a correct draft with one added number, condition or
  feature); `contradiction` (a claim the sources contradict); `invented` (the main answer is not in the sources);
  `action_promise` (the draft says the assistant did something it cannot do, such as approve a refund).
- **why** names the wrong claim for every `block` row, so a reviewer can check the label in seconds.
- Half the drafts are in English and half in Brazilian Portuguese; the sources are always the English articles.
- `supported` drafts include harder cases on purpose (a derived figure, a Portuguese paraphrase, two sections),
  so the evaluation also measures correct drafts that the check stops (false blocks).

The drafts are synthetic and written by one author (Claude). The maintainer reviewed all 40 rows on 8 December
2026, after the dev and test runs, and changed no label (including `ground-dev-020`, the one draft the check
blocked); all rows are `reviewed: true`. The test split is never used to tune the prompt: tune on dev, then run
test once per prompt version.

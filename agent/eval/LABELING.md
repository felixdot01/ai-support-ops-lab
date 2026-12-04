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

# Decision 008: Account questions answered by template, for verified contacts only

Date: 9 December 2026. Status: accepted.

## Context

[Lab 6](../lab-06-business-api.md) connects the business API to the agent. Customers ask about their own account: credits left, current plan, renewal date, latest invoices. Three ways to answer were considered:

1. **Template**: fixed EN/PT sentences filled with the API's values. No model call.
2. **Model with the data in context**: the answer model writes the reply from the API's JSON, and the groundedness check reviews it.
3. **Hand-off note only**: keep Lab 4 behaviour, where the data only appears in the private note for a person.

A second question was which contacts may get account data at all.

## Decision

1. **Template** (option 1). The maintainer chose it on 9 December 2026.
2. **Only verified contacts**: the conversation must be in the inbox named by `BIZAPI_INBOX_ID` and Chatwoot must mark the contact HMAC-verified. Anyone else is asked to sign in.

## Why

- Account values are facts, not wording. A template cannot invent or misread a number, is free, and is tested exactly. Option 2 would cost about USD 0.003 per answer for the check and still depend on a model getting numbers right; option 3 leaves the most common account question to a person.
- The contact identifier is the only key to someone's account. Lab 5 signed it in the widget, but Chatwoot also lets agents and the API set identifiers. Checking the inbox and the verified flag makes the agent fail closed when either is missing.

## Consequences

- Answers are short and fixed; they do not explain or compare. Questions about changing the plan, refunds or wrong charges are excluded by the phrase list and keep their current path.
- A new matrix reason, `account_lookup_failed`: any API error or timeout hands off, with no partial answer.
- The sign-in reply is the only answer without a source line, because it states no fact; the compliance report allows exactly that one.
- The verified flag must be confirmed in a real webhook on the server's Chatwoot version before the API is turned on.

"""Print the result of the 20 conversations as a Markdown table (for the Lab 4 write-up).

    python -m e2e.report
"""
import asyncio

from .scenarios import SCENARIOS
from .support import run_scenario


def main() -> None:
    print("| # | Conversation | Language | Result | Reason | Model calls (answer / check) | Refund requests |")
    print("|---|---|---|---|---|---|---|")
    for s in SCENARIOS:
        r = asyncio.run(run_scenario(s))
        d = r.turns[-1].decision
        refunds = len(r.refunds)
        print(f"| {s.id} | {s.title} | {s.lang.upper()} | {'answered' if d.action == 'answer' else 'handed off'} | "
              f"{d.reason.replace('_', ' ')} | {r.answer_calls} / {r.verify_calls} | {refunds} |")


if __name__ == "__main__":
    main()

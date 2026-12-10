"""Support operations dashboard (Lab 9). Reads one events file, never writes, never shows customer text.

    streamlit run analytics/hefstai_analytics/dashboard.py -- /path/to/events.sqlite3

The public demo (Streamlit Community Cloud) runs analytics/streamlit_app.py, which generates the synthetic load.
Run it on your own computer against the synthetic file or a copy of the production events from the backup, or
on the VPS bound to 127.0.0.1 and reached through an SSH tunnel. It is never exposed through Caddy.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # `streamlit run` does not add the package root

from hefstai_analytics.metrics import compute, load  # noqa: E402
from hefstai_analytics.voc import CATEGORY_NAMES, REASON_NAMES, pct  # noqa: E402

BLUE = "#257de0"  # one series per chart: the first categorical slot of the dataviz reference palette


def bars(data: dict, label: str, names: dict | None = None, title: str = "") -> alt.Chart:
    frame = pd.DataFrame({label: [(names or {}).get(k, k) for k in data], "Conversations": list(data.values())})
    return (alt.Chart(frame, title=title).mark_bar(color=BLUE, cornerRadiusEnd=4, size=14)
            .encode(x=alt.X("Conversations:Q", title=None, axis=alt.Axis(tickMinStep=1, format="d")),  # counts
                    y=alt.Y(f"{label}:N", sort="-x", title=None, axis=alt.Axis(labelLimit=260, labelOverlap=False)),
                    tooltip=[label, "Conversations"]).properties(height=alt.Step(30)))


def main(path: str | None = None) -> None:
    path = path or (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("EVENTS_DB", ""))
    st.set_page_config(page_title="Hefstai support operations", layout="wide")
    st.title("Support operations")
    if not path or not Path(path).is_file():
        st.error("Pass the events file: streamlit run analytics/hefstai_analytics/dashboard.py -- events.sqlite3")
        return
    rows, source = load(path)
    m = compute(rows)
    if source.startswith("synthetic"):
        st.warning(f"Synthetic data: {source}. Not real customers.")
    st.caption(f"{m['period']['first_day']} to {m['period']['last_day']}, {m['conversations']} conversations, "
               f"{m['messages']} customer messages. No customer text is stored.")

    tiles = st.columns(3) + st.columns(3)  # two rows of three, so no value is cut on a narrow screen
    tiles[0].metric("AI resolution", pct(m["ai_resolution_rate"]), help="Answered by the AI and never handed off")
    tiles[1].metric("Handed off", pct(m["handoff_rate"]))
    tiles[2].metric("SLA compliance", pct(m["sla"]["compliance"]),
                    help="Handed-off conversations without a breach of the first-human-reply target")
    tiles[3].metric("Bot first response p95", f"{(m['bot_first_response_ms']['p95'] or 0) / 1000:.1f} s")
    tiles[4].metric("API cost / conversation", f"${m['cost_per_conversation_usd'] or 0:.4f}",
                    help="Model API spend per conversation, in US dollars")
    tiles[5].metric("Estimated CSAT", pct(m["csat_estimate"]), help="A proxy, not a survey: see the lab doc")

    daily = pd.DataFrame({"Day": pd.to_datetime(list(m["daily_conversations"])),
                          "Conversations": list(m["daily_conversations"].values())})
    st.altair_chart(alt.Chart(daily, title="Conversations per day").mark_line(color=BLUE, strokeWidth=2, point=True)
                    .encode(x=alt.X("Day:T", title=None,  # one tick per day, also on a wide screen
                                  axis=alt.Axis(format="%d %b", tickCount={"interval": "day", "step": 1})),
                            y=alt.Y("Conversations:Q", title=None, axis=alt.Axis(tickMinStep=1, format="d")),
                            tooltip=[alt.Tooltip("Day:T", format="%d %b"), "Conversations"]),
                    use_container_width=True)

    left, right = st.columns(2)
    left.altair_chart(bars(m["contact_reasons"], "Topic", CATEGORY_NAMES, "Why customers contact support"),
                      use_container_width=True)
    right.altair_chart(bars(m["handoff_reasons"], "Reason", REASON_NAMES, "Why the AI handed off (messages)"),
                       use_container_width=True)
    left, right = st.columns(2)
    left.altair_chart(bars(m["knowledge_gaps"], "Topic", CATEGORY_NAMES, "Help-center gaps"), use_container_width=True)
    right.altair_chart(bars(m["top_articles"], "Article", None, "Most cited articles (answers)"),
                       use_container_width=True)

    st.subheader("SLA by plan")
    st.dataframe(pd.DataFrame([{"Plan": p, "Handed off": v["handed_off"], "Warnings": v["warnings"],
                                "Breaches": v["breaches"], "Compliance": pct(v["compliance"])}
                               for p, v in m["sla"]["by_plan"].items()]), hide_index=True)
    st.caption("Plan 'unknown' is a customer who was not verified in the widget; the checker uses the Free target.")

    st.subheader("English and Portuguese")
    st.dataframe(pd.DataFrame([{"Language": k, "Conversations": v["conversations"], "AI resolution": pct(v["ai_resolution"])}
                               for k, v in m["by_language"].items()]), hide_index=True)


if __name__ == "__main__":  # `streamlit run` executes the file as __main__; streamlit_app.py imports it
    main()

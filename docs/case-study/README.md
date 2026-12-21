# DEP Events Hub: project case study

This folder explains why DEP Events Hub exists, how it was built, what it shows, and why each main design choice won over the alternatives. Most of the interesting work in this project is in those trade-offs, so they get a chapter of their own.

**Live app:** https://dep-events-hub.apps.vibecamp.ph/ · **Code:** this repository · **Author:** Katherine Bulac, for the Data Engineering Pilipinas (DEP) community

## In 30 seconds

DEP runs DataMasters, AI Study Group, Open Track and other event series on Meetup. But Meetup shows one event at a time, and it can't answer an organizer's real questions: are we growing, which series is fading, what draws a crowd, who should we invite back to speak? DEP Events Hub pulls the group's full event history from the Meetup GraphQL API, groups the events into series, compares recent months with the months before, and states each answer in one sentence. Around that it adds the community workflows Meetup lacks: a booking calendar for speakers, one feedback rating per person per event, sponsor offers, and a moderator page. Each of these uses Google sign-in.

| At a glance | |
|---|---|
| Data | 114 past events (Oct 2023 – Dec 2026), 5,574 RSVPs, 6,372 members, 35 named speakers, 8 series (live data, 18 Dec 2026) |
| Stack | Python 3.11, Streamlit, pandas, Plotly, SQLite, Docker, Dokploy, GitHub Actions |
| Size | ~6,400 lines of application code, 263 automated tests, 50 pull requests, built Mar–Dec 2026 |
| Quality gates | ruff, black, mypy and pytest on every push and pull request |

## Chapters

| # | Chapter | Answers |
|---|---|---|
| 00 | [Project overview](00_PROJECT_OVERVIEW.md) | What problem, for whom, why it matters, what it found, what to do next |
| 01 | [Data sources](01_DATA_SOURCES.md) | Where every number comes from, how often it refreshes, what is wrong with it |
| 02 | [Architecture and pipeline](02_ARCHITECTURE_AND_PIPELINE.md) | How data flows from Meetup to the page, how to run it, where to look when it breaks |
| 03 | [Design decisions](03_DESIGN_DECISIONS.md) | Why X and not Y, for every major choice |
| 04 | [Analysis and dashboards](04_ANALYSIS_AND_DASHBOARDS.md) | Each page's questions, how to read it, the statistics behind it and their caveats |
| 05 | [Challenges and learnings](05_CHALLENGES_AND_LEARNINGS.md) | The hardest problems, how they were found and fixed, and what they taught |
| 06 | [Limitations and next steps](06_LIMITATIONS_AND_NEXT_STEPS.md) | What the app can't tell you yet, and what to build next |
| 07 | [Data model](07_DATA_MODEL.md) | Every table, how they join, and the rule behind each column |

## How to read this

| If you want | Read |
|---|---|
| A 5-minute overview | This page, then the [design decisions summary table](03_DESIGN_DECISIONS.md#summary) |
| The full story in 15 minutes | [00 Overview](00_PROJECT_OVERVIEW.md), [03 Design decisions](03_DESIGN_DECISIONS.md), [05 Challenges](05_CHALLENGES_AND_LEARNINGS.md) |
| The data and the statistics | [01 Data sources](01_DATA_SOURCES.md), [07 Data model](07_DATA_MODEL.md) and [04 Analysis](04_ANALYSIS_AND_DASHBOARDS.md) |
| To run or maintain it | [02 Architecture and pipeline](02_ARCHITECTURE_AND_PIPELINE.md) and the main [README](../../README.md) |

Operational docs live one level up: [production readiness](../production_readiness.md), [recovery runbook](../recovery_runbook.md), [calendar features](../calendar_features.md). Setup and configuration are in the main [README](../../README.md).

## Handover checklist

What someone taking over the project needs, and where to find it:

| Question | Answer | Where |
|---|---|---|
| Can it run from this repository alone? | Yes, with a Meetup token. Without one, page tests run on a temporary snapshot | [02 · Run order](02_ARCHITECTURE_AND_PIPELINE.md#run-order) |
| No credentials or machine paths committed? | Yes. Secrets come from the environment or `secrets.toml`, with `.env.example` and `secrets.toml.example` as templates; runtime databases and the member export stay out of Git | [01 · Privacy](01_DATA_SOURCES.md#privacy) |
| Can a manager read the findings in under 3 minutes? | Yes | [00 · Key insights and recommendations](00_PROJECT_OVERVIEW.md) |
| Can a new analyst read the dashboards and the data? | Each page's questions, how to read it and its caveats; every table and column | [04](04_ANALYSIS_AND_DASHBOARDS.md), [07](07_DATA_MODEL.md) |
| Can a new data engineer rebuild and check it? | Exact commands, `make check` for the CI gates, and a table of where to look when something breaks | [02](02_ARCHITECTURE_AND_PIPELINE.md) |
| Are limitations stated? | Data, technical, risks and next steps | [06](06_LIMITATIONS_AND_NEXT_STEPS.md) |

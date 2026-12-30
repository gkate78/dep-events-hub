# 06 · Limitations and next steps

## A. Data limitations

- **RSVPs are not attendance.** Meetup's count is people who said yes. Turnout, especially for free online events, is lower and unknown.
- **Missing speakers.** Only 35 of 114 past events name a speaker, so speaker rankings and the invite-back list are lower bounds.
- **Small samples.** Most series hold 3–15 events a year, so changes of ±15% can still be noise. The status rules reduce false alarms, but they can't remove them.
- **Short member history.** Daily counts start in December 2026. Earlier months are estimates from join dates that can't see people who left.
- **Series depend on titles.** A renamed or unusual title can land in the catch-all "Talks & Workshops" until a rule is added.
- **Ratings are new.** The feedback system enforces one rating per person, but there aren't enough ratings yet to compare series.
- **One source.** Registration forms (demographics, first-timers), recordings and social channels aren't joined in yet.

## B. Technical limitations

- **One instance.** SQLite allows one writer at a time, so the app runs as one container. Several replicas would need Postgres.
- **Streamlit constraints.** Full reruns, components in iframes, and widget state that differs between the test runner and a real browser. Browser checks are manual (Playwright scripts run before merging), not yet in CI.
- **Backups stay on the same server.** They survive a bad deploy or damaged data, but not the loss of the server. The S3 upload is built in but not set up yet.
- **No central monitoring.** A failed refresh or backup can alert a Discord channel, but nothing notices when a job never starts or the site is down.
- **Hard-coded thresholds.** ±15%, 3 events, 180 days and 8/10 events per weekday are constants, chosen by judgment and not tuned on data.
- **Unused code.** `compute_pulse` is still in `metrics.py` with its tests, though no page uses it.
- **Styling depends on Streamlit's page structure.** The booking dialog's scrolling and the header rely on element names and order that Streamlit can change, so each Streamlit upgrade needs a browser check.

## C. Future enhancements

1. **Confidence intervals on changes.** A bootstrap interval for the median change per series, shown as a range, once samples allow it.
2. **Join registration data.** Bring in DEP's registration forms (the earlier `dep-meetup-dashboard` project) for first-timer rates and RSVP-to-attendance ratios. At that point, moving transforms into dbt models over a small warehouse becomes worth it.
3. **Alerts.** Notify a moderator when the site is down or the snapshot is over 36 hours old, which also catches a job that never ran.
4. **Browser tests in CI.** Run the Playwright scenarios (booking, rating, sponsor, admin) against a test build on every PR.
5. **Speaker prompts.** When an event has no speaker, prompt moderators on the Admin page to add one, raising speaker coverage from a third.
6. **Postgres when it's needed.** Migrate the runtime data before running several replicas or adding many moderators.

## D. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Meetup changes or limits its API | No fresh data | Snapshot fallback; the official GraphQL schema is versioned |
| Bind mount misconfigured on a deploy | Ratings and bookings silently lost | Paths documented with the deploy checklist; daily backups; restore runbook |
| Email provider limit (Gmail ~500/day) | Notifications stop | Requests still save; switch to Mailjet by configuration |
| A moderator account is compromised | Wrong status changes | Every change records who and when; remove the account from `MODERATOR_EMAILS` |
| Misreading a small-sample change | Wrong decision about a series | "Too few events" status, minimum counts, period always stated |

# Lessons learned

Notes from building OncoQuery, kept for the next project.

## Data
- **Simulate volume deliberately.** The first Synthea run (2,000 patients) produced about
  three infusion visits a day across all clinics, too few for monthly metrics by clinic.
  Raising the population to 8,000 and restricting to patients with an active cancer
  diagnosis gave realistic daily volumes.
- **Check derived metrics against intuition early.** Chair utilization first came out at
  6–12%, which no infusion center would accept. The cause was too many chairs and too
  long opening hours in the simulation, not the formula. Scaling chairs to volume brought
  it to 23–47%.
- **Repo size is a design constraint.** The database grew past 50 MB, which is awkward for
  GitHub and Streamlit Cloud. Trimming clinical history to the window the metrics need and
  making dbt staging models views (not tables) brought it to 26 MB with no loss.
- **Inject known problems, then prove the checks find them.** Logging every injected
  issue made it possible to measure the data-readiness checks (100% of injected rows found,
  no false alarms) instead of just asserting they work. The checks also found things that
  weren't injected on purpose: a time zone mismatch between Synthea timestamps and clinic
  times, and pre-made pharmacy orders (62.6% of orders, placed the day before the
  visit) that would inflate turnaround unless the definition excludes them.

## Definitions
- **Most "wrong answers" are definition disagreements.** Plausible alternative SQL for the
  same question often differs only slightly from the golden answer (an average of averages
  vs. a pooled average; including vs. excluding arrived-not-seen visits). Writing each
  metric's definition, formula and aggregation rule down was the only way to make "correct"
  testable.
- **Pin "today".** Questions like "last month" have no stable answer unless the date is
  fixed. Anchoring to 2026-12-01 made the test set reproducible.

## Evaluation
- **Test the test set.** Running the golden SQL through the real pipeline (guardrails,
  scorer) as an "oracle" caught golden queries the guardrails rejected and comparisons the
  scorer got wrong, before any model was involved.
- **Compare values, not SQL text.** Two correct queries rarely look alike. The scorer
  compares result values with a rounding tolerance, ignores row order and column names,
  and allows extra columns.
- **Measure the flag, not just accuracy.** "How often is an unflagged answer correct?" is
  the number a manager cares about. An empty-looking result (all nulls) was initially not
  flagged; a test case caught it.

## Engineering
- **Library versions move fast.** DuckDB 2.0 errors when a previous result is still open,
  so queries fetch everything at once. Streamlit 1.68's `st.navigation`, `st.pills` and
  `width="stretch"` replaced older patterns. Checking current docs saved debugging time.
- **Fail clearly without secrets.** A missing API key originally surfaced as a raw
  `TypeError`. The app now says plainly that live answers are off and still works in demo
  mode.
- **Design for a phone.** Long chart labels squeezed the bars to nothing at phone width;
  short labels with the full text on hover fixed it.

## Integrity
- No number in the app or README is typed by hand: accuracy comes from saved run files,
  data figures from the code that computes them. Until a run exists, the app and README
  say so.

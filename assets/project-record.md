# Workbench design

The interface pairs two request timing plots on the same scale. A striped bar is an HTTP 504. A solid orange bar is a response that missed the budget, even if it returned HTTP 200. The inspector compares the same request in both plots and supports pointer, touch, and keyboard input. Mobile places the controls and verdict ahead of the plots.

## Verification record

- Edge desktop at 1440 by 1060 and touch emulation at 390 by 844. Replayed a verified fix, a rejected timeout increase, and an escalation without a measured candidate. Checked keyboard inspection, focus, fixture restoration on reload, JSON export with request timings, and horizontal reflow.
- Added the count of requests outside budget beside the verdict after reviewing the first desktop and mobile render. Retested the recovered and rejected candidates and inspected both final layouts.
- Eight tests, lint, formatting, and the 12-variant offline evaluation passed. The Docker runtime and configured live endpoint were unavailable in the initial verification environment.

The review view now uses direct buttons for the concrete fixes. Request plots, evidence, and checks are available on demand. Browser verification at desktop and mobile widths covered both catalog changes, the connection repair, the missing-evidence case, keyboard inspection, and JSON export.

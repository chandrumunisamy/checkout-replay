# Workbench design

The console reads like a working incident file. The incident selector, observed dependency spans, and replay findings stay on the same page. The primary interaction switches the proposal source and reruns the workload, so a candidate that removes errors while missing the latency budget is easy to inspect.

The interface uses semantic controls, a muted paper background, a column for fixture selection, and a compact before-and-after table. The layout stacks on narrow screens. System fonts and local assets keep the console independent of external requests.


## Verification record
- Edge desktop at 1440 by 1080 and touch emulation at 390 by 844. Replayed a verified fix, a rejected timeout increase, and a missing-evidence escalation. Checked keyboard focus, fixture restoration on reload, JSON download, and horizontal reflow.
- Mobile initially hid span IDs and required scrolling to find the result. The final console shows IDs at narrow widths and moves focus to Verification when a run completes.
- Offline evaluation, provider contract tests, package build, and worker stdin/stdout protocol passed. The isolated Docker run blocked on a missing runtime. The configured live-model endpoint was unreachable.

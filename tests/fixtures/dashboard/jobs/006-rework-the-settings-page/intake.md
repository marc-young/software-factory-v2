DECISION: ACCEPT
RISK: high
SURFACES: ui

## Summary
- The author answered: email and password are **Account**; theme and language are **Display**.
- The change touches the settings form and its save handler.

## Reasoning
1. The form is user-facing, so a `ui` reviewer is routed.
2. Saving now writes two records, so the risk is high.

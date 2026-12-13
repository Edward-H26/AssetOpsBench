# Repair workflow development results

Code commit `77c236d4`, based on main `aec8630a`. Insomnia job `14372954` ran eight development scenarios in three agent configurations with Granite 3.3 8B. The two CausalDiagnosis configurations used a 2048-token chat output limit. Plan-Execute kept its existing 500-token limit. This output-budget difference limits cross-framework comparison.

| Agent | Episodes | Correct diagnosis | Verifier Pass |
|---|---:|---:|---:|
| CausalDiagnosis + diagnostic MCP | 8 | 7 | 3 |
| CausalDiagnosis without diagnostic MCP | 8 | 0 | 0 |
| Plan-Execute + diagnostic MCP | 8 | 0 | 0 |

The three verifier passes were S1, S2 and S8 with diagnostic MCP. All three reached the step limit. These are development runs, and each configuration has one run per scenario.

- [Per-episode scores](scores.csv)
- [Step-level trace excerpts](trace.md)
- [Failure attribution and replay controls](findings.md)

The replay controls use recorded actions or controlled replacements and are excluded from the table. The archive includes derived results and trace excerpts. Full model inputs, raw telemetry and hidden episode files are kept in the local experiment archive.

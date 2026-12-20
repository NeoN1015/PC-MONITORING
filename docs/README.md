# NeoN PC Monitor: documentation

A Windows app that estimates what one home PC costs to run: live watts on a desktop widget, a 3D model of the
desk, billing-cycle cost, a calendar of sessions, per-app screen time and energy, and a desktop widget.
Every number is an estimate built from the wattages you enter, not a meter reading.

## Reading order

| # | Document | For |
|---|----------|-----|
| 1 | [Overview](01-overview.md) | What it does, features, glossary, where files are |
| 2 | [User guide](02-user-guide.md) | Every page, the widget, settings, shortcuts |
| 3 | [System architecture](03-architecture.md) | Threads, data flow, startup, diagrams (Mermaid) |
| 4 | [Data model](04-data-model.md) | SQLite tables, `config.json` keys, example queries |
| 5 | [Power and cost model](05-power-and-cost-model.md) | Every formula, with a worked example |
| 6 | [Module reference](06-module-reference.md) | Every file, class and function |
| 7 | [Rendering and performance](07-rendering-and-performance.md) | 3D pipeline, frame loop, timings |
| 8 | [Build and release](08-build-and-release.md) | Building the exe, install folder, shortcuts, updating safely |
| 9 | [Testing](09-testing.md) | Unit tests, the real-data recheck, UI checks |
| 10 | [Troubleshooting and limits](10-troubleshooting-and-limits.md) | Fixes, limits of the estimate, bug history |
| 11 | [Research paper](11-research-paper.md) | The method as an IEEE-style paper: related work, model, verification, 22 references |
| 12 | [Anomaly detection](12-anomaly-detection.md) | The LSTM autoencoder, schedule check and crash flags; training and evaluation |

Users: read 1, 2, 10. Developers: 3–9. Method and sources: 5 and 11.


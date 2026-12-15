# FFIP · Final evaluation

**15 December 2026 · Apple Silicon, local Docker Compose, synthetic PaySim data**

[Demo](demo/ffip-investigation.mp4) · [Reproduce WP8](reports.md) · [Design and recovery](architecture.md) · [Aggregate run record](benchmarks/wp8-system.json)

The deterministic report is the default. On four invented investigations, the local language model selected two more of the twelve priorities agreed by the reviewer. Both methods showed the same underlying facts. On ten replay alerts, AI ranking added around 0.85 seconds to the median request time in the first comparison. The small study supports offering the model as a second view. It cannot establish analyst time savings, better decisions or safer payments.

## 1. Did the summaries prioritise the right facts?

The project owner reviewed four scenario descriptions and agreed three priorities per scenario before the comparison. The [benchmark file](benchmarks/wp8-cases.json) holds the frozen tool inputs, priorities and expected wording. All four investigations, including scores and attributions, are invented. The human review covered priorities. The exact text and source-value checks are engineering references. There was no independent panel, blind rating of generated reports or assessment of real fraud.

Each method received the same inputs. The fixed ranking favours fired rules, prior alerts and major model terms. Local Qwen selected three distinct keys from a constrained list without seeing the answer key. Neither method can generate a disposition. The common renderer supplies all statements and source values.

| Investigation | Reviewed priorities | Fixed matches | AI matches | What the AI missed |
| --- | --- | ---: | ---: | --- |
| A · First transfer | New-recipient rule and both history gaps | 2/3 | 3/3 | All three selected |
| B · Burst of transfers | Frequency rule, sender network, earlier alerts | 2/3 | 2/3 | Earlier alerts |
| C · Established recipient | Recipient totals, recipient network, negative term | 1/3 | 2/3 | Negative model contribution |
| D · Missing explanation | Missing terms and both history gaps | 2/3 | 2/3 | Missing sender history |
| **Total** | **12 priority slots** | **7/12** | **9/12** | |

The score is the unordered overlap of three selected keys with three reference keys. Failures contribute zero matches. The same topic can occur in several investigations. These twelve slots are correlated, and the four cases are too few for a general superiority claim. In B and C, reading only the AI priorities would hide evidence worth reviewing.

### Grounding and generation

| First run, four attempts per method | Deterministic | Local AI |
| --- | ---: | ---: |
| Valid structured reports with correct scope | 4/4 | 4/4 |
| Exact finding text | 37/37 | 37/37 |
| Correct evidence ID, source and values | 37/37 | 37/37 |
| Unique required findings present and grounded | 37/37 | 37/37 |
| Unsupported or duplicate findings | 0 | 0 |
| Summaries reconstructed from three valid citations | 4/4 | 4/4 |
| Priority recall at three | 58.3% | 75.0% |
| Median generation and validation | 0.324 ms | 1,069.981 ms |
| Maximum generation and validation | 0.767 ms | 1,648.116 ms |
| Total input / output tokens | 0 / 0 | 769 / 105 |
| External API charge per investigation | $0 | $0 |

[First comparison](benchmarks/wp8-compose.json) · [Repeat](benchmarks/wp8-repeat.json) · [Evaluator](../src/fraud_platform/reports/evaluate.py)

The repeat selected the same keys. Median times were 0.487 ms and 436.226 ms. These clocks start after loading each frozen input and include rendering, model calls when enabled, serialisation and response validation. They exclude database retrieval, container startup, model download and grading. The zero charge measures external API fees. Electricity, hardware, local compute and reviewer time were not priced.

The evaluator compares each claim with a keyed text reference and its attached values with the corresponding input record. It verifies scope, distinct highlights and exact summary reconstruction. An unavailable or invalid response stays in the attempt and completeness denominators. The result measures fidelity to four prepared evidence bundles. Equal grounding is expected because the model chooses keys and the renderer writes the statements. This experiment does not test unconstrained language generation.

Reproduce with `make evaluate-agent`. The [pinned image](../compose.yaml) ran llama.cpp with four CPU threads, a 4,096-token context and one inference slot. The [verified model](../scripts/agent_model.py) was Qwen2.5 1.5B Instruct Q4_K_M. Sampling used temperature zero, seed 42 and a 96-token response limit. The per-run folder under `artifacts/wp8/evaluation/` includes individual reports and `results.json`. Timings can vary with system load and prompt caching.

## 2. Does the report work through the full stack?

A restored copy of the application database held all 6,362,620 payments and the existing step-601 predictions. A disposable case linked all ten replay alerts. The [HTTP checker](../scripts/check_reports.py) requested both reports for every alert through Nginx, alternating which method ran first. The ten inputs here are PaySim alerts. They have no human priority labels and are separate from the four reviewed scenarios.

| Run · ten requests per method | Fixed median / max | AI median / max |
| --- | ---: | ---: |
| [First](benchmarks/wp8-http.json) | 17.107 / 24.486 ms | 870.291 / 1,061.041 ms |
| [Repeat](benchmarks/wp8-http-repeat.json) | 15.176 / 18.512 ms | 557.593 / 974.023 ms |

These serial timings include local HTTP, Nginx, FastAPI, database retrieval, rendering, optional inference and decoding the response. Source checks and case creation are outside the timed section. Both methods returned the same 92 findings across the ten reports, with matching input hashes. Checks included the alert snapshot, earlier payment examples, profile totals, graph edges, citations and unchanged case history. The repeat also compared rule observations and extreme signed contributions. This verifies agreement with the application’s evidence sources. It cannot independently prove every shared data source correct. [WP7](wp7-validation.md) separately compared recipient history with the source CSV.

To reproduce on a disposable copy, follow the [recovery procedure](architecture.md#backup-and-recovery). Open a case from a step-601 alert and link the other nine in **Record findings**. Set `FFIP_DASHBOARD_PORT` to that clone’s port and run `python3 scripts/check_reports.py --case CASE_ID --agent`, replacing `CASE_ID` with the new numeric ID.

## 3. What did the complete system achieve?

The rows below separate the earlier first-pass measurements from WP8's reuse of stored predictions. Each number links to its own workload and limitations.

| Question | Measured result | Evidence |
| --- | --- | --- |
| Did ingestion reconcile? | 6,362,620 payments, 9,073,900 accounts, 8,213 positive labels, zero rejects. The 2,708-payment retry added zero rows. Extending the sample inserted about 8,194 rows/s. | [WP2 import](wp2-validation.md) |
| Did the account index help? | A full-size 24-hour lookup fell from 222.4245 to 0.0730 ms median. The index cost 191.14 MiB. A full grouping took 749.93 ms before and 796.80 ms after indexing, versus 162.03 ms in DuckDB. | [WP3 query plans](wp3-validation.md) |
| Did behaviour and graph inputs improve selection? | Unweighted LightGBM AP moved from 0.992160 to 0.993255 with behaviour. Adding network features left AP unchanged. Removing balance features reduced it to 0.314216. | [WP4 comparisons](wp4-validation.md) |
| What happened on later payments? | The frozen policy flagged 1,598 of 1,600 positives among 103,573 payments, with zero observed false alerts. Calibration worsened Brier score from 0.000010566 to 0.000037877. | [Holdout and uncertainty](wp4-validation.md) · [Model card](model-card.md) |
| How fast was new scoring? | 865 new scores at 161.58 payments/s. Median and p95 were 5.23 and 6.89 ms end to end, and 0.126 and 0.172 ms for the model alone. | [WP5 Compose measurements](benchmarks/wp5-compose.json) |
| Could the run be traced? | All 865 predictions linked to the experiment. At 24 simulated hours the delayed labels showed ten true alerts and 855 true negatives. Amount and type drift exceeded the configured limit. | [WP6 monitoring](wp6-validation.md) |
| Did WP8 reproduce the decisions? | All 865 were reused. All encoded features, probabilities and scores verified, including ten explained alerts. There were zero retries. The 235.85 payments/s rate measures retrieval of existing decisions. | [WP8 system run](benchmarks/wp8-system.json) |

The first-time scoring run exceeded the 100 payments/s objective and met the 100 ms median and 250 ms p95 request objectives on this single-client workload. No concurrency or production capacity claim follows. The selected query returned one row and benefited from an index that did little for a scan. PaySim’s balance pattern is highly informative, and the final 23 simulated hours contain only positives. These results cannot establish real-bank accuracy or business savings.

## 4. Verification and recovery

- `make check` passed Ruff, formatting, strict mypy and 156 Python unit tests. `make plan` emitted the migration SQL. `make wp8-agent` reached `0007_reports`, passed **183 Python tests** including 27 PostgreSQL integration tests, and built and passed six frontend tests. Coverage.py measured **81.55%** of the Python application statements, 2,246 of 2,754. This excludes frontend, SQL, host scripts and migrations. Some CLI paths are exercised outside the coverage process.
- The empty test database downgraded to base and upgraded again. All 27 integration tests passed afterwards. They check read restrictions even in a read-write transaction, linked-alert scope, absence of analyst text, same-hour and future exclusion, and unchanged case records. Unit tests reject forged keys, invalid model output and stale revisions.
- Headless Chrome followed [the recorded case](demo/ffip-investigation.mp4) on a disposable restore. The walkthrough captured recipient evidence, compared drafts, expanded a source, downloaded JSON and exercised a simulated reviewer’s inconclusive outcome. A 390-pixel-wide viewport showed the report without horizontal page overflow. The main dashboard retained zero cases, ten alerts and 865 predictions.
- The first [restore drill](benchmarks/wp8-system.json) dumped the 476,800,517-byte application archive in 34.593 seconds and restored it in 77.224 seconds. The tracking database restored in 0.284 seconds. A second drill on the demo copy preserved three cases, thirteen evidence snapshots and four status-history records. Application and tracking restores took 92.032 and 0.266 seconds. These are command durations, excluding provisioning and verification. The [backup guide](architecture.md#backup-and-recovery) lists the files and volumes outside this exercise.

All WP8 measurements are local. The [workflow](../.github/workflows/ci.yml) also runs the standalone deterministic evaluation, proxy smoke test and disposable restore on CI fixtures. The local model is optional and excluded from hosted checks. No external deployment was performed.

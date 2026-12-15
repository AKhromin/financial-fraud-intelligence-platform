# WP8 · Case reports and local ranking

[Watch the walkthrough](demo/ffip-investigation.mp4) · [Evaluation](wp8-validation.md) · [Architecture and recovery](architecture.md)

## Start locally

From a completed WP7 checkout with Docker Desktop running, choose one command.

| Command | Effect |
| --- | --- |
| `make wp8` | Verify the stack and step-601 replay, start the dashboard, and run the four fixed-rule examples. No language model required. |
| `make wp8-agent` | Also download and verify the local model, enable AI ranking, and compare both methods. |
| `make evaluate` | Run the deterministic benchmark alone. The four inputs are included, so no PaySim data or running database is needed. |
| `make evaluate-agent` | Run the same standalone comparison with the local model. |
| `make check-backup` | Dump the project databases and compare them with a separate fresh restore. Pause writes first. |
| `make down` | Stop the stack, including the language model, and retain named volumes and local files. |

The full workflow uses Python 3.10+ for the host scripts and the pinned Python 3.12 worker image. New installations need [the data and training steps](../README.md#import-paysim) first. Use `make wp2`, `make wp3`, `make wp4` and `make wp6` in order. Check the model pin as described in the [API guide](backend.md). WP8 includes the WP7 checks. A repeated replay can reuse existing decisions. It never creates demo cases, records reviews or changes model approvals.

The optional [download helper](../scripts/agent_model.py) verifies a 1,117,320,736-byte [Qwen2.5 1.5B Instruct Q4_K_M file](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9) under `artifacts/wp8/models/`. A checksum mismatch stops startup and preserves the file. Allow room for the model and the pinned llama.cpp image. The CPU container has a 3 GiB memory limit, four threads and one inference slot. It runs only on an internal Compose network with no host port or database credentials. No API key or paid service is needed. Running `make wp8` after an AI session turns off AI calls in the dashboard. Use `make down` to release the model container too.

## Inspect an alert

1. Open the [alert queue](http://127.0.0.1:3000/#/alerts). Select a scored alert and check its policy, threshold and TreeSHAP contributions. For the recorded walkthrough, look for `paysim-6259530`. Numerical database IDs vary between installations.
2. Follow the recipient to see the payments before step 601. Return to the alert. Select **Create case** or open an existing investigation. **Open investigation** saves a new case, the linked alert snapshot and any requested account snapshot.
3. In **Investigation report**, select a linked alert if the case has several. Choose **Deterministic report**. Expand any priority to see its evidence ID, source and values. **All findings and sources** includes counterevidence and information gaps, even when the summary omits them.
4. With the model enabled, choose **Local AI ranking**. Switch between the drafts for the same alert. The dashboard checks that the evidence fingerprints match. Refresh after changing a case or if the underlying history changed.
5. **Download report JSON** exports the current draft from the browser. The server stores no generated drafts. Keep exports outside Git. **Save findings** is a separate human action that writes the review and increments the case revision. A closed case needs an outcome and rationale.

![Report for synthetic alert 6 with three expandable citations and a separate review form](demo/report.png)

### Recheck an existing case

```sh
python3 scripts/check_reports.py --case 1 --agent
```

Substitute an existing case ID. Omit `--agent` in deterministic mode. The [checker](../scripts/check_reports.py) reads each linked alert in turn. It compares the reports with prediction snapshots, rule observations, model terms, account totals, selected earlier payments and graph edges. It checks that the case and its history are unchanged. The output under `artifacts/wp8/http/` contains counts and timings. For a different port, set `FFIP_DASHBOARD_PORT` as for WP7.

## API contract

`POST /api/v1/cases/{case_id}/analyse` generates a read-only draft. Use the latest revision and one alert linked to that investigation. The alert is the unit of analysis because payments on the same case can have different historical cutoffs, models and scoring contexts.

```json
{
  "alert_id": 6,
  "revision": 1,
  "method": "deterministic"
}
```

The method defaults to `deterministic`. The only other value is `agent`. Unknown fields, caller-supplied evidence, SQL, instructions, destinations and outcomes are rejected. A missing link returns 404, a stale revision 409, invalid input 422 and unavailable inference 503. A failed AI request leaves the fixed report available. It never counts as a successful AI response.

| Report field | Interpretation |
| --- | --- |
| `case_id`, `revision`, `alert_id`, `snapshot_id` | Identify the investigation revision, linked alert and immutable WP7 alert evidence row. |
| `context`, `before_step`, `evidence_sha256` | Identify the scoring stream, exclusive history boundary and fingerprint of the typed input used for this draft. |
| `highlights`, `investigation_summary` | Three distinct evidence IDs and their exact cited statements. |
| `supporting_evidence`, `contradictory_evidence`, `information_gaps` | Full findings with source and underlying data. A negative contribution lowers the raw margin. It does not make a payment legitimate. |
| `risk_assessment` | The original prediction’s risk band. The ranking model cannot change it. |
| `recommended_next_action`, `requires_human_review` | Always `HUMAN_REVIEW` and `true`. No payment action exists. |
| `method`, `usage` | Ranking method and local token counts. Fixed ranking has no token usage. |

## What is frozen

The [SQL function](../migrations/sql/0007/reports.sql) projects the saved payment, model version, score, terms and rules. It derives both account IDs and the cutoff from that record. The query excludes review notes, the case title, outcomes and simulator labels. Receipt history, graphs and earlier alerts are computed at request time. A late arrival with an earlier step can therefore change the draft. A previously captured WP7 account snapshot remains unchanged.

For each party the tool returns the full earlier activity totals and one example from the latest active hour. Source and external ID break within-hour ties for display. A self-payment counts once in total activity and on each side of sent and received totals. The network uses two hops and at most four neighbours per expansion, up to 21 nodes. Related alerts share at least one party, use the same scoring context and precede the focal step. The query returns at most five, sorted by step and alert ID. Multiple model versions can produce distinct alerts for one payment.

An ID such as `EV-1-recipient_network` identifies the recipient network finding for alert snapshot 1. Use it together with the evidence fingerprint and exported data to identify the exact query result. Absence of a link in a bounded graph does not establish that two parties are unrelated.

## Why constrain the model

The [report builder](../src/fraud_platform/reports/draft.py) creates a common set of cited findings. It always includes the payment and model score, the largest positive and negative terms where present, rule hits, historical context and gaps. Fixed ranking gives precedence to fired rules, earlier alerts and model contributions. The [agent](../src/fraud_platform/reports/agent.py) receives only eligible finding keys and their rendered text. Its task is to choose three review priorities.

The model has no SQL interface, free-form narrative field, credentials or authority to edit a case. The application validates response length, uniqueness, membership in this particular set, completion status and token counts. It composes the summary from the selected statements. This makes the choice of priorities the experimental variable. The [comparison](wp8-validation.md) shows why reviewers still need the complete evidence.

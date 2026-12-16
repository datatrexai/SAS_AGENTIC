# SAS Programming Assistant

Table shell and specifications in; reviewed, traceable SAS program out.

A Streamlit app in which Claude acts as a production statistical programmer. Through an
**MCP server** it reads only what one table needs (the shell, the ADaM spec for the datasets it
uses, a profile of the data, the CRF to SDTM mapping and the house standards), then writes the SAS
program to a defined standard (the **skill**). The app checks the program and a named programmer
approves it before it is released.

> **All study content is fictional.** Study ZX101-301 and the drug ZX-101 are invented for the
> demo. There is no real sponsor, protocol or subject data in this repository.

## What it shows

| Step | What happens |
|---|---|
| 1. Choose shell | Pick one of three table shells, or upload your own JSON shell |
| 2. Confirm inputs | See exactly what the AI will read, including a **context budget** (≈ tokens per input) |
| 3. Generate | Claude calls read-only MCP tools, then returns the SAS program plus traceability notes |
| 4. QC | Static checks against shell and spec, and an **independent Python double-programme** of the expected results |
| 5. Approve | A named reviewer approves or returns the program. Approval is blocked while any check fails. Everything goes to the audit trail |

Without an API key the app runs in **reference mode**, using three hand-written gold-standard programs in `examples/`,
so it can be shown anywhere.

## Why it fits in the context window

The model never receives the whole study. Tools return one shell and the spec slices for its
datasets, and a *profile* of the data (values and ranges), never subject-level rows. One table uses
about 10–12k tokens of input plus about 5k for the program, whatever the size of the study. Step 2
shows the numbers for each shell.

## Repository layout

```
app.py                          Streamlit app (orchestration, QC, approval, audit)
mcp_server/server.py            FastMCP server, read-only tools
skills/sas-tlf-programming/     SKILL.md: the SAS programming standard Claude follows
data/study/                     Mock study: study_info.json, crf_spec.csv (aCRF -> SDTM),
                                adam_spec.csv, programming_standards.md, shells/*.json
data/adam/                      Mock ADaM data (ADSL, ADAE, ADLB) as CSV
qc/static_checks.py             Rule-based review of the SAS code
qc/expected.py                  Independent Python double-programme (SAS-style rounding)
examples/*.sas                  Reference (gold-standard) programs for the three shells
scripts/generate_mock_study.py  Regenerates the mock data (fixed seed)
scripts/load_mock_data.sas      Loads the CSVs into SAS datasets (e.g. SAS OnDemand)
```

## The three shells

- **T-14.1.1** Demographics and baseline characteristics (continuous and categorical, Total column)
- **T-14.3.1.2** TEAEs by SOC and PT (subject counting, frequency sort, big N from ADSL)
- **T-14.3.4.1** Lab shift from baseline to worst post-baseline (3×3 per arm, parameter-specific denominators)

The data has deliberate traps a good program must handle: two randomised subjects who were never dosed (excluded from
safety), one subject who received a different treatment from the one planned (actual vs planned), pre-treatment AEs
(not treatment-emergent), and empty categories that must still show 0.

## Run locally

```bash
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # add your key, or skip for reference mode
streamlit run app.py
```

## Deploy on Streamlit Community Cloud

1. Push this folder to a GitHub repository (all folders, not just the files at the top level).
2. On share.streamlit.io choose **Create app**, pick the repo, branch `main` and main file `app.py`.
3. Under **Advanced settings → Secrets**, paste the contents of `secrets.toml.example` with your real key.
4. Deploy. The status lights at the top should show **Study library** and **AI programmer** in green.

## Limits

- **SAS does not run on Streamlit Cloud.** The app generates and checks programs; it does not execute them. To run them,
  load the data with `scripts/load_mock_data.sas` in SAS OnDemand, SAS 9.4 or Viya, run the program and compare its RTF
  with the expected results in step 4.
- Static checks are rule-based and can miss logic errors; the double-programme comparison and the human review are the
  real controls.
- The audit trail is a CSV on the app's disk. On Streamlit Cloud it resets when the app restarts; a real deployment would
  write to a database.

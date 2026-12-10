# EHR laboratory result availability audit

A reproducibility package for auditing whether recorded laboratory results are temporally eligible at a prediction cutoff. Includes four Python entry points, two aggregate reference outputs, and a verification record. This is a technical package, not a manuscript, peer-reviewed study, or clinical decision tool. OpenAI ChatGPT assisted with the analysis scripts, verification, and documentation.

## Data and citations

Obtain only `admissions.csv.gz` and `labevents.csv.gz` from the [v2.2 demo hospital directory](https://physionet.org/content/mimic-iv-demo/2.2/hosp/). Put these files in a local `input/` directory. The repository does not redistribute the source tables, row-level results, or patient identifiers. The aggregate JSON files record hashes for the two input files.

- Johnson et al. [MIMIC-IV Clinical Database Demo, v2.2](https://doi.org/10.13026/dp1f-ex47), PhysioNet (2023), released under the [Open Data Commons Open Database License v1.0](https://opendatacommons.org/licenses/odbl/1-0/).
- Johnson et al. [MIMIC-IV, v1.0](https://doi.org/10.13026/s6n6-xd98), PhysioNet (2021), the parent dataset cited as requested by the demo provider. Only the openly released demo was used here.
- Pollard et al. [PhysioNet as a global platform for biomedical research](https://doi.org/10.1038/s44360-026-00096-z), Nature Health (2026), the dataset page's requested PhysioNet citation.
- [MIMIC-IV `labevents` documentation](https://mimic.mit.edu/docs/iv/modules/hosp/labevents.html) for `charttime` and `storetime`.

## Reproduce

Run from the repository root with Python 3.12 and a Python SQLite build supporting `unixepoch()`. No third-party Python packages are needed. To run only the synthetic experiment and interval checks, use `python3 audit.py --output synthetic-results.json` without an input directory.

```sh
mkdir -p .rerun
python3 audit.py --input input --output .rerun/baseline.json
python3 check_aggregates.py input .rerun/baseline.json
python3 audit_fixed_windows.py --input input --output .rerun/equal-window.json
python3 check_fixed_windows_sql.py input .rerun/equal-window.json --baseline .rerun/baseline.json
cmp baseline-results.json .rerun/baseline.json
cmp equal-window-results.json .rerun/equal-window.json
```

## What is counted

The public demo audit uses a fixed cohort of 245 recorded admissions lasting at least 24 hours. It counts laboratory rows at each cutoff, not unique tests, model features, or patients. Both the cumulative and final-two-hour checks use closed event windows. Among valid pairs, a row is flagged when recorded source storage is strictly after the cutoff; missing and inverted times are reported separately.

The demonstration data do not show when a downstream model could read a particular result version. Added lags and the synthetic replay are scenarios. These outputs do not estimate performance in practice or clinical outcomes. Equal-length windows do not make the contributing admissions or tests identical.

## Comparing cumulative and equal-length windows

These counts are taken from [`baseline-results.json`](baseline-results.json) and [`equal-window-results.json`](equal-window-results.json). The numerator is the number of valid timestamp pairs whose recorded storage time falls strictly after the cutoff. The denominator is the number of valid pairs in that window.

| Hours after admission | Cumulative window: late / valid | Final two hours: late / valid | Admissions with candidate rows in final two hours |
| --- | ---: | ---: | ---: |
| 6 | 990/5,275 (18.77%) | 781/1,761 (44.35%) | 77 |
| 12 | 1,034/9,863 (10.48%) | 837/1,347 (62.14%) | 71 |
| 24 | 488/15,346 (3.18%) | 377/693 (54.40%) | 41 |

The observed ordering depends on which records are eligible: the cumulative fraction is highest at 6 hours, while the final-two-hour fraction is highest at 12 hours. The equal-length windows hold the lookback duration fixed, but the contributing admissions and records still differ. The contrast does not establish a timing trend in the same records or an effect of elapsed time. It says nothing about when a downstream model received the result.

A follow-up could compare admissions that contribute valid pairs to all three windows and standardize by test type if feasible. Neither check is included in the current results, and neither would establish causality. To check the published percentages without using any row-level records, divide the late count by the valid-pair count in each JSON file. For example, the 6-hour equal-length window has `781 / 1761 = 0.44349801249290177`. The [verification log](verification.txt) describes the separate source-data reruns.

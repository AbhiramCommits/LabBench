# LabBench Validation Report

- Run: 20261230T065224706363Z
- Mode: `simulated`
- Lab: dev-lab
- Validation: passed=48 failed=0 skipped=0 total=48

## Per-host pass/fail matrix

| host | os_family | passed | failed | skipped | total |
| --- | --- | --- | --- | --- | --- |
| linux-host-1 | linux | 12 | 0 | 0 | 12 |
| linux-host-2 | linux | 12 | 0 | 0 | 12 |
| win-host-1 | windows | 12 | 0 | 0 | 12 |
| win-host-2 | windows | 12 | 0 | 0 | 12 |

## Multipath failover recovery times (ms)

| host | os_family | min | median | p95 | max | restore median | io_errors | corrupted | pass |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linux-host-1 | linux | 3748.87 | 4574.73 | 4679.68 | 4679.68 | 1610.12 | 244 | False | True |
| linux-host-2 | linux | 3679.4 | 4031.18 | 4324.26 | 4324.26 | 1783.4 | 226 | False | True |
| win-host-1 | windows | 4652.09 | 5049.94 | 5452.98 | 5452.98 | 2275.88 | 44 | False | True |
| win-host-2 | windows | 4104.01 | 4597.98 | 4619.07 | 4619.07 | 2290.03 | 39 | False | True |

## Configuration drift

- none

## TRIAGE

No failures. All configurations passed.

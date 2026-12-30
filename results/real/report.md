# LabBench Validation Report

- Run: 20261230T072136645666Z
- Mode: `real`
- Lab: real-lab
- Validation: passed=24 failed=0 skipped=0 total=24

## Per-host pass/fail matrix

| host | os_family | passed | failed | skipped | total |
| --- | --- | --- | --- | --- | --- |
| linux-host-1 | linux | 12 | 0 | 0 | 12 |
| linux-host-2 | linux | 12 | 0 | 0 | 12 |

## Multipath failover recovery times (ms)

| host | os_family | min | median | p95 | max | restore median | io_errors | corrupted | pass |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| linux-host-1 | linux | 8145.91 | 8393.26 | 8628.15 | 8628.15 | 3742.45 | 0 | False | True |
| linux-host-2 | linux | 8194.82 | 8399.96 | 8623.26 | 8623.26 | 3558.32 | 0 | False | True |

## Configuration drift

- none

## TRIAGE

No failures. All configurations passed.

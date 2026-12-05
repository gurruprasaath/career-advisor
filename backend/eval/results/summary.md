### Baselines on the same 24 (role, profile) pairs

| metric | Full system | Single prompt | Popularity list |
|---|---|---|---|
| n | 24 | 24 | 24 |
| steps_mean | 7.83 | 7.83 | 8.0 |
| prereq_violations_per_plan | 0.0 | 0.25 | 1.17 |
| plans_with_prereq_violation_% | 0.0 | 20.8 | 83.3 |
| coverage_top5_mean | 1.0 | 0.417 | 0.942 |
| steps_outside_gap_list_% | 0.0 | 33.1 | 16.7 |
| unmapped_steps_% | 0.0 | 32.4 | 0.0 |
| resources_per_plan | 11.1 | 15.7 | 12.5 |
| resources_from_catalog_% | 100.0 | 7.2 | 100.0 |
| resources_youtube_% | 1.1 | 2.7 | 1.3 |
| urls_ok_% | 95.5 | 53.2 | 98.7 |
| urls_dead_% | 1.5 | 22.9 | 1.3 |
| urls_blocked_% | 3.0 | 23.9 | 0.0 |
| urls_unchecked_% | 0.0 | 0.0 | 0.0 |
| plans_with_dead_url_% | 16.7 | 95.8 | 16.7 |
| steps_without_resources_% | 0.0 | 0.0 | 0.0 |
| total_weeks_median | 22.5 | 17.5 | None |
| plans_with_week_violation_% | 0.0 | 0.0 | None |
| fgcr_mean | 4.16 | None | None |
| pass_rate_% | 100.0 | None | None |
| revisions_mean | 0 | None | None |
| seconds_mean | 22.5 | 18.0 | 0.0 |
| llm_calls_mean | 2 | 1 | 0 |

### Ablations on the same 8 pairs

| metric | Full system | No Verifier | No rule caps | No retrieval |
|---|---|---|---|---|
| n | 8 | 8 | 8 | 8 |
| steps_mean | 7.5 | 7.5 | 7.5 | 7.5 |
| prereq_violations_per_plan | 0.0 | 0.0 | 0.0 | 0.0 |
| plans_with_prereq_violation_% | 0.0 | 0.0 | 0.0 | 0.0 |
| coverage_top5_mean | 1.0 | 1.0 | 1.0 | 1.0 |
| steps_outside_gap_list_% | 0.0 | 0.0 | 0.0 | 0.0 |
| unmapped_steps_% | 0.0 | 0.0 | 0.0 | 0.0 |
| resources_per_plan | 10.6 | 10.6 | 10.6 | 15.0 |
| resources_from_catalog_% | 100.0 | 100.0 | 100.0 | 5.0 |
| resources_youtube_% | 1.2 | 1.2 | 1.2 | 0.8 |
| urls_ok_% | 96.5 | 96.5 | 96.5 | 42.5 |
| urls_dead_% | 1.2 | 1.2 | 1.2 | 46.7 |
| urls_blocked_% | 2.4 | 2.4 | 2.4 | 10.8 |
| urls_unchecked_% | 0.0 | 0.0 | 0.0 | 0.0 |
| plans_with_dead_url_% | 12.5 | 12.5 | 12.5 | 100.0 |
| steps_without_resources_% | 0.0 | 0.0 | 0.0 | 0.0 |
| total_weeks_median | 23.5 | 27.4 | 23.0 | 24.1 |
| plans_with_week_violation_% | 0.0 | 0.0 | 0.0 | 0.0 |
| fgcr_mean | 4.09 | None | 4.12 | 3.25 |
| pass_rate_% | 100.0 | None | 100.0 | 0.0 |
| revisions_mean | 0 | None | 0 | 2 |
| seconds_mean | 26.4 | 39.1 | 17.1 | 60.6 |
| llm_calls_mean | 2 | 1 | 2 | 19 |

### Paired differences vs the full system (bootstrap 95% CI: low, high, mean)

```
single_prompt - full | coverage_top5: [-0.692, -0.467, -0.583]
single_prompt - full | dead_url_rate: [0.205, 0.378, 0.286]
single_prompt - full | prereq_violations: [0.083, 0.458, 0.25]
single_prompt - full | steps_outside_gap_list: [0.214, 0.425, 0.315]
popularity - full | coverage_top5: [-0.142, 0.0, -0.058]
popularity - full | dead_url_rate: [-0.004, -0.0, -0.002]
popularity - full | prereq_violations: [0.875, 1.417, 1.167]
popularity - full | steps_outside_gap_list: [0.089, 0.26, 0.167]
no_verifier - full | coverage_top5: [0.0, 0.0, 0.0]
no_verifier - full | dead_url_rate: [0.0, 0.0, 0.0]
no_verifier - full | prereq_violations: [0.0, 0.0, 0.0]
no_verifier - full | steps_outside_gap_list: [0.0, 0.0, 0.0]
no_rule_caps - full | coverage_top5: [0.0, 0.0, 0.0]
no_rule_caps - full | dead_url_rate: [0.0, 0.0, 0.0]
no_rule_caps - full | prereq_violations: [0.0, 0.0, 0.0]
no_rule_caps - full | steps_outside_gap_list: [0.0, 0.0, 0.0]
no_retrieval - full | coverage_top5: [0.0, 0.0, 0.0]
no_retrieval - full | dead_url_rate: [0.391, 0.608, 0.504]
no_retrieval - full | prereq_violations: [0.0, 0.0, 0.0]
no_retrieval - full | steps_outside_gap_list: [0.0, 0.0, 0.0]
```

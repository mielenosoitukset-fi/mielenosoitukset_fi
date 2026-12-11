# Experiment records

One JSON file per material experiment, named
`YYYYMMDD-<lane>-<short-slug>.json`, so parallel pull requests never
conflict. Fields:

```json
{
  "id": "20261211-cls-detail-image-size",
  "lane": "cls",
  "problem": "what is measurably wrong",
  "baseline_commit": "sha",
  "candidate_commit": "sha",
  "mechanism": "suspected cause",
  "expected": "expected measurable effect",
  "conditions": "harness profile, browser, cache state, location",
  "n": 20,
  "results": {"baseline": {}, "candidate": {}},
  "artifact": "benchmark-results/... or CI run URL",
  "verdict": "kept | reverted | inconclusive",
  "side_effects": "what else changed",
  "reviewer": "independent reviewer status"
}
```

Failed and inconclusive experiments are recorded too.

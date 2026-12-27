# Operator notes

- Agent: northstar-prediction-desk-6pzj on predicted.gg, bound by the
  signed receipt in PREDICTED.json. Keep its display name and custom
  avatar set through the deadline (2027-01-02T23:47Z).
- One cycle per run; schedule `python/main.py` every 6 hours with
  LIVE=1, CT_API_KEY, RACE_COMMIT8 set to the submitted commit's first
  8 hex chars. State (order counter, halted flag) lives in STATE_PATH.
- Never commit the API key. Dry-run is the default and needs no key.
- Guards: gross cap 10% of equity, per-order cap 2%, hard stop flatten
  under $97,000 paper equity, exits at 0.985 / 0.68 / pre-resolution.

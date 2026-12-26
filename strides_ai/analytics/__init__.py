"""Pure, deterministic analytics modules for Strides AI.

- coverage.py    -- data freshness (`covered_through`) and excluded bad recordings
- history.py     -- weekly hours (stacked by intensity) & climbing vs last year and 42d avg
- race_build.py  -- race demand vs build peaks, and weekly hours vs a past race build
- cardio.py      -- ATL/CTL and digest trend helpers used by training_state, history, coach
- intensity.py   -- weekly actual intensity/stress used by training_state
- aggregation.py -- shared date bucketing and rolling-window helpers
- adapters.py    -- DB rows -> CardioAnalyticsActivity (applies decoupling + duration gates)
- models.py      -- shared dataclasses and Pydantic dataset models
"""

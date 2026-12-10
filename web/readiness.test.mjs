import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';

const source = readFileSync(new URL('./src/readiness/types.ts', import.meta.url), 'utf8');
const compiled = ts.transpile(source, { module: ts.ModuleKind.ES2022 });
const r = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

test('formatRpe and rpeLabel handle integers, halves and nulls', () => {
  assert.equal(r.formatRpe(null), '—');
  assert.equal(r.formatRpe(7), '7');
  assert.equal(r.formatRpe(7.5), '7.5');
  assert.equal(r.rpeLabel(8), 'Very hard');
  assert.equal(r.rpeLabel(null), '');
});

test('rpeTone, sleepTone and sorenessTone classify effort and recovery bands', () => {
  assert.equal(r.rpeTone(3), 'green');
  assert.equal(r.rpeTone(6), 'yellow');
  assert.equal(r.rpeTone(9), 'red');

  assert.equal(r.sleepTone(5), 'green');
  assert.equal(r.sleepTone(3), 'default');
  assert.equal(r.sleepTone(2), 'yellow');

  assert.equal(r.sorenessTone(1), 'green');
  assert.equal(r.sorenessTone(3), 'default');
  assert.equal(r.sorenessTone(4), 'yellow');
  assert.equal(r.sorenessTone(5), 'red');
});

test('baseline delta labels compare against 28d medians cleanly', () => {
  const baselines = {
    window_days: 28,
    min_samples: 5,
    resting_hr_median: 48,
    resting_hr_count: 10,
    hrv_ms_median: 60,
    hrv_ms_count: 10,
  };
  assert.equal(r.rhrDeltaLabel(54, baselines), '+6 vs 28d (48)');
  assert.equal(r.rhrDeltaLabel(48, baselines), 'at 28d median (48)');
  assert.equal(r.rhrDeltaLabel(54, null), null);

  assert.equal(r.hrvDeltaLabel(48, baselines), '-20% vs 28d (60)');
  assert.equal(r.hrvDeltaLabel(60, baselines), 'at 28d median (60)');
});

test('readinessSummaryChips orders flags first and highlights autonomic deviations', () => {
  const entry = {
    date: '2026-12-08',
    sleep_quality: 2,
    soreness: 4,
    resting_hr: 55,
    hrv_ms: 48,
    niggle: true,
    illness: true,
    notes: 'tight calf',
  };
  const baselines = {
    window_days: 28,
    min_samples: 5,
    resting_hr_median: 48,
    resting_hr_count: 10,
    hrv_ms_median: 60,
    hrv_ms_count: 10,
  };
  const chips = r.readinessSummaryChips(entry, baselines);
  assert.deepEqual(
    chips.map((c) => [c.key, c.tone]),
    [
      ['illness', 'red'],
      ['niggle', 'yellow'],
      ['sleep', 'yellow'],
      ['soreness', 'yellow'],
      ['rhr', 'yellow'],
      ['hrv', 'yellow'],
    ],
  );
  assert.deepEqual(r.readinessSummaryChips(null), []);
});

test('hasAnyReadinessValue detects empty vs populated payloads', () => {
  const empty = {
    sleep_quality: null,
    soreness: null,
    resting_hr: null,
    hrv_ms: null,
    niggle: false,
    illness: false,
    notes: '   ',
  };
  assert.equal(r.hasAnyReadinessValue(empty), false);
  assert.equal(r.hasAnyReadinessValue({ ...empty, niggle: true }), true);
  assert.equal(r.hasAnyReadinessValue({ ...empty, sleep_quality: 4 }), true);
  assert.equal(r.hasAnyReadinessValue({ ...empty, notes: 'hot' }), true);
});

test('localDateIso formats YYYY-MM-DD in local time', () => {
  assert.equal(r.localDateIso(new Date(2026, 11, 8, 23, 30)), '2026-12-08');
});

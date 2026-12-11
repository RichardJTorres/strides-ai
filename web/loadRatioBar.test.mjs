import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';

const source = readFileSync(new URL('./src/ui/loadRatio.ts', import.meta.url), 'utf8');
const compiled = ts.transpile(source, { module: ts.ModuleKind.ES2022 });
const mod = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

test('computeLoadRatioBar returns null for missing or non-finite ratios', () => {
  assert.equal(mod.computeLoadRatioBar(null), null);
  assert.equal(mod.computeLoadRatioBar(undefined), null);
  assert.equal(mod.computeLoadRatioBar(Number.NaN), null);
  assert.equal(mod.computeLoadRatioBar(Number.POSITIVE_INFINITY), null);
  assert.equal(mod.computeLoadRatioBar(Number.NEGATIVE_INFINITY), null);
});

test('computeLoadRatioBar maps default thresholds to balanced track segments', () => {
  const layout = mod.computeLoadRatioBar(1.05);
  assert.equal(layout.min, 0.4);
  assert.equal(layout.max, 1.8);
  assert.equal(layout.low, 0.8);
  assert.equal(layout.high, 1.3);
  assert.equal(layout.zone, 'optimal');
  assert.equal(layout.zoneLabel, 'Optimal');
  assert.equal(layout.clamped, null);

  // Segments sum to 100%
  assert.ok(Math.abs(layout.lowPct + layout.optimalWidthPct + layout.highWidthPct - 100) < 1e-9);
  // 1.05 is the midpoint of [0.8, 1.3] -> midpoint of [lowPct, highPct]
  const optimalMid = (layout.lowPct + layout.highPct) / 2;
  assert.ok(Math.abs(layout.markerPct - optimalMid) < 1e-9);
});

test('computeLoadRatioBar classifies zones at and across threshold boundaries', () => {
  assert.equal(mod.computeLoadRatioBar(0.79).zone, 'low');
  assert.equal(mod.computeLoadRatioBar(0.8).zone, 'optimal');
  assert.equal(mod.computeLoadRatioBar(1.3).zone, 'optimal');
  assert.equal(mod.computeLoadRatioBar(1.31).zone, 'high');
});

test('computeLoadRatioBar clamps out-of-range ratios to track ends', () => {
  const zero = mod.computeLoadRatioBar(0);
  assert.equal(zero.markerPct, 0);
  assert.equal(zero.clamped, 'low');
  assert.equal(zero.zone, 'low');

  const veryLow = mod.computeLoadRatioBar(0.15);
  assert.equal(veryLow.markerPct, 0);
  assert.equal(veryLow.clamped, 'low');
  assert.equal(veryLow.zone, 'low');

  const veryHigh = mod.computeLoadRatioBar(2.4);
  assert.equal(veryHigh.markerPct, 100);
  assert.equal(veryHigh.clamped, 'high');
  assert.equal(veryHigh.zone, 'high');
});

test('computeLoadRatioBar respects custom thresholds and ignores invalid ones', () => {
  const custom = mod.computeLoadRatioBar(1.1, { acwr_low: 0.9, acwr_high: 1.4 });
  assert.equal(custom.min, 0.5);
  assert.equal(custom.max, 1.9);
  assert.equal(custom.low, 0.9);
  assert.equal(custom.high, 1.4);
  assert.equal(custom.zone, 'optimal');

  const invalid = mod.computeLoadRatioBar(1.0, { acwr_low: 1.5, acwr_high: 0.8 });
  assert.equal(invalid.low, 0.8);
  assert.equal(invalid.high, 1.3);

  const nonPositive = mod.computeLoadRatioBar(1.0, { acwr_low: 0, acwr_high: 1.3 });
  assert.equal(nonPositive.low, 0.8);
  assert.equal(nonPositive.high, 1.3);

  const nanThresholds = mod.computeLoadRatioBar(1.0, { acwr_low: Number.NaN, acwr_high: 1.3 });
  assert.equal(nanThresholds.low, 0.8);
  assert.equal(nanThresholds.high, 1.3);
});

test('Today loadZone labels stay in sync with LOAD_RATIO_ZONE_LABELS', async () => {
  const promptsSource = readFileSync(new URL('./src/pages/today/prompts.ts', import.meta.url), 'utf8');
  const promptsCompiled = ts.transpile(promptsSource, { module: ts.ModuleKind.ES2022 });
  const today = await import(`data:text/javascript;base64,${Buffer.from(promptsCompiled).toString('base64')}`);
  const t = { acwr_low: 0.8, acwr_high: 1.3 };

  assert.equal(today.loadZone(0.6, t).label, mod.LOAD_RATIO_ZONE_LABELS.low);
  assert.equal(today.loadZone(1.0, t).label, mod.LOAD_RATIO_ZONE_LABELS.optimal);
  assert.equal(today.loadZone(1.5, t).label, mod.LOAD_RATIO_ZONE_LABELS.high);
});

import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';

// Load units.ts as a data URL so analyticsData.ts's relative import resolves in node:test.
const unitsSource = readFileSync(new URL('./src/units.ts', import.meta.url), 'utf8');
const unitsCompiled = ts.transpile(unitsSource, { module: ts.ModuleKind.ES2022 });
const unitsUrl = `data:text/javascript;base64,${Buffer.from(unitsCompiled).toString('base64')}`;

const source = readFileSync(new URL('./src/pages/analytics/analyticsData.ts', import.meta.url), 'utf8')
  .replace(/from\s+["']\.\.\/\.\.\/units["']/, `from "${unitsUrl}"`);
const compiled = ts.transpile(source, { module: ts.ModuleKind.ES2022 });
const analytics = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

test('shapeHistoryWeeks preserves null gaps for unsynced weeks and converts climbing', () => {
  const weeks = [
    {
      week_start: '2026-12-07', status: 'partial',
      total_hours: 4.2, easy_hours: 2.0, moderate_hours: 1.0, hard_hours: 0.7, no_hr_hours: 0.5,
      ctl_hours_per_week: 5.4, last_year_hours: 6.0, climb_m: 1000, last_year_climb_m: 500,
    },
    {
      week_start: '2026-12-14', status: 'not_synced',
      total_hours: null, easy_hours: null, moderate_hours: null, hard_hours: null, no_hr_hours: null,
      ctl_hours_per_week: null, last_year_hours: 5.0, climb_m: null, last_year_climb_m: 300,
    },
  ];

  const imp = analytics.shapeHistoryWeeks(weeks, 'imperial');
  assert.equal(imp[0].climb, 3281);
  assert.equal(imp[0].noHr, 0.5);
  assert.equal(imp[1].total, null);
  assert.equal(imp[1].ctl, null);
  assert.equal(imp[1].climb, null);
  assert.equal(imp[1].lastYear, 5.0);
});

test('shapeRaceWeeks preserves null for unsynced and unplanned weeks', () => {
  const rows = analytics.shapeRaceWeeks([
    { t_week: 12, label: 'T-12', week_start: '2026-12-14', status: 'not_synced', actual_hours: null, planned_hours: null, baseline_hours: 6.0 },
    { t_week: 8, label: 'T-8', week_start: '2027-01-11', status: 'future', actual_hours: null, planned_hours: 5.5, baseline_hours: 7.0 },
  ]);
  assert.equal(rows[0].actual, null);
  assert.equal(rows[0].planned, null);
  assert.equal(rows[1].actual, null);
  assert.equal(rows[1].planned, 5.5);
  assert.equal(rows[1].baseline, 7.0);
});

test('coachDraft formats question and computed sentence without sending anything', () => {
  const text = analytics.coachDraft('How much have I been doing?', 'Last 4 full weeks: 5.6 h/wk.');
  assert.match(text, /^How much have I been doing\?/);
  assert.match(text, /5\.6 h\/wk/);
});

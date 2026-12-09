import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';

const source = readFileSync(new URL('./src/pages/today/prompts.ts', import.meta.url), 'utf8');
const compiled = ts.transpile(source, { module: ts.ModuleKind.ES2022 });
const today = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

test('selectNextRace prioritizes the earliest upcoming A-race over earlier B/C races', () => {
  const races = [
    { id: 1, date: '2026-06-01', name: 'Past 10K', priority: 'A' },
    { id: 2, date: '2026-06-20', name: 'Tune-up 10K', priority: 'B' },
    { id: 3, date: '2026-07-25', name: 'Summer Marathon', priority: 'A', target_time: '3:15:00', sport: 'run' },
    { id: 4, date: '2026-09-10', name: 'Fall Marathon', priority: 'A' },
  ];
  const chosen = today.selectNextRace(races, '2026-06-15');
  assert.equal(chosen.name, 'Summer Marathon');
  assert.equal(chosen.isARace, true);
  assert.equal(chosen.daysOut, 40);
  assert.equal(chosen.weeksOut, 5);
  assert.equal(chosen.countdown, 'In 5w 5d');
  assert.equal(chosen.target_time, '3:15:00');
});

test('selectNextRace falls back to earliest upcoming race when no A-race is scheduled', () => {
  const races = [
    { id: 1, date: '2026-06-16', name: 'Local 5K', priority: 'C' },
    { id: 2, date: '2026-06-29', name: 'Half Marathon', priority: 'B' },
  ];
  const chosen = today.selectNextRace(races, '2026-06-15');
  assert.equal(chosen.name, 'Local 5K');
  assert.equal(chosen.isARace, false);
  assert.equal(chosen.daysOut, 1);
  assert.equal(chosen.countdown, 'Tomorrow');
});

test('selectNextRace handles race day, exact weeks, and no upcoming races', () => {
  const raceDay = today.selectNextRace([{ date: '2026-06-15', name: 'Big Race', priority: 'A' }], '2026-06-15');
  assert.equal(raceDay.daysOut, 0);
  assert.equal(raceDay.countdown, 'Race day');

  const exactWeeks = today.selectNextRace([{ date: '2026-07-13', name: '4-Week Race' }], '2026-06-15');
  assert.equal(exactWeeks.daysOut, 28);
  assert.equal(exactWeeks.countdown, 'In 4 weeks');

  assert.equal(today.selectNextRace([{ date: '2026-06-01', name: 'Old Race' }], '2026-06-15'), null);
  assert.equal(today.selectNextRace([], '2026-06-15'), null);
});

test('loadZone classifies ratio against backend thresholds', () => {
  const t = { acwr_low: 0.8, acwr_high: 1.3 };
  assert.equal(today.loadZone(null, t), null);
  assert.equal(today.loadZone(0.65, t).label, 'Fresh');
  assert.equal(today.loadZone(1.05, t).label, 'Optimal');
  assert.equal(today.loadZone(1.42, t).label, 'High fatigue');
});

test('findNextPlannedSession skips today and non-training entries', () => {
  const entries = [
    { id: 1, date: '2026-06-15', kind: 'rest', workout_type: 'Rest' },
    { id: 2, date: '2026-06-16', kind: 'travel', workout_type: 'Travel' },
    { id: 3, date: '2026-06-18', kind: 'workout', workout_type: 'Long Run' },
    { id: 4, date: '2026-06-17', kind: 'workout', workout_type: 'Tempo Run' },
  ];
  const next = today.findNextPlannedSession(entries, '2026-06-15');
  assert.equal(next.id, 4);
  assert.equal(next.workout_type, 'Tempo Run');
});

test('buildPromptStarters builds debrief, today workout, race check, and conflict starters for cardio', () => {
  const nextRace = today.selectNextRace(
    [{ date: '2026-07-27', name: 'Cascade Half', priority: 'A' }],
    '2026-06-15',
  );
  const starters = today.buildPromptStarters({
    mode: 'running',
    todayStr: '2026-06-15',
    todayEntries: [{ id: 10, date: '2026-06-15', kind: 'workout', workout_type: 'Tempo Run' }],
    recentActivity: {
      id: 42,
      name: 'Sunday Long Run',
      date: '2026-06-14',
      sport_type: 'Run',
      deep_dive_report: 'cached',
    },
    nextRace,
    conflicts: [
      { kind: 'ramp_high', date: '2026-06-15', detail: 'Week is +35% vs baseline', hard: false },
    ],
  });

  assert.equal(starters.length, 4);
  assert.equal(starters[0].id, 'debrief-recent');
  assert.match(starters[0].draft, /Sunday Long Run.*yesterday/);
  assert.deepEqual(starters[0].attachActivity, {
    id: 42,
    name: 'Sunday Long Run',
    date: '2026-06-14',
    sport_type: 'Run',
    deep_dive_report: '1',
  });
  assert.equal(starters[1].id, 'today-workout');
  assert.match(starters[1].draft, /today's Tempo Run/);
  assert.equal(starters[2].id, 'race-check');
  assert.match(starters[2].draft, /Cascade Half in 6 weeks/);
  assert.equal(starters[3].id, 'conflict');
});

test('buildPromptStarters adapts when today has nothing planned or workout is already done', () => {
  const nothingPlanned = today.buildPromptStarters({
    mode: 'cycling',
    todayStr: '2026-06-15',
    todayEntries: [],
    recentActivity: null,
    nextRace: null,
    conflicts: [],
  });
  assert.ok(nothingPlanned.some((s) => s.id === 'plan-today'));
  assert.ok(nothingPlanned.some((s) => s.id === 'adjust-week'));

  const completed = today.buildPromptStarters({
    mode: 'running',
    todayStr: '2026-06-15',
    todayEntries: [{ id: 10, date: '2026-06-15', kind: 'workout', workout_type: 'Easy Run' }],
    todayCompliance: {
      10: {
        date: '2026-06-15',
        entry_id: 10,
        workout_type: 'Easy Run',
        status: 'completed',
        planned_distance_km: 8,
        actual_distance_km: 8.2,
        matched_activity_id: 77,
        note: 'on target',
      },
    },
    recentActivity: { id: 77, name: 'Morning Easy Run', date: '2026-06-15', sport_type: 'Run' },
    nextRace: null,
    conflicts: [],
  });
  assert.equal(completed[0].id, 'debrief-recent');
  assert.ok(!completed.some((s) => s.id === 'today-workout'));
});

test('buildPromptStarters returns strength-focused starters in lifting mode', () => {
  const starters = today.buildPromptStarters({
    mode: 'lifting',
    todayStr: '2026-06-15',
    todayEntries: [],
    recentActivity: { id: 99, name: 'Lower Body A', date: '2026-06-13', sport_type: 'WeightTraining' },
    nextRace: null,
    conflicts: [],
  });
  assert.equal(starters.length, 4);
  assert.equal(starters[0].id, 'debrief-recent');
  assert.equal(starters[0].attachActivity.id, 99);
  assert.deepEqual(
    starters.slice(1).map((s) => s.id),
    ['lifting-next', 'lifting-progression', 'lifting-deload'],
  );
});

test('buildPromptStarters handles multi-workout days, blocked days, streak-at-risk, and stale activities', () => {
  const multi = today.buildPromptStarters({
    mode: 'running',
    todayStr: '2026-06-15',
    todayEntries: [
      { id: 1, date: '2026-06-15', kind: 'workout', workout_type: 'Strength' },
      { id: 2, date: '2026-06-15', kind: 'workout', workout_type: 'Tempo Run' },
    ],
    todayCompliance: {
      1: {
        date: '2026-06-15',
        entry_id: 1,
        workout_type: 'Strength',
        status: 'completed',
        planned_distance_km: null,
        actual_distance_km: null,
        matched_activity_id: 501,
        note: 'done',
      },
    },
    recentActivity: { id: 500, name: 'Old Run', date: '2026-06-10', sport_type: 'Run' },
    nextRace: null,
    conflicts: [],
    streakWeekStatus: 'at_risk',
  });
  assert.ok(!multi.some((s) => s.id === 'debrief-recent'));
  assert.ok(multi.some((s) => s.id === 'today-workout' && s.draft.includes('Tempo Run')));
  assert.ok(multi.some((s) => s.id === 'streak-save'));

  const blocked = today.buildPromptStarters({
    mode: 'running',
    todayStr: '2026-06-15',
    todayEntries: [],
    isBlockedToday: true,
    recentActivity: null,
    nextRace: null,
    conflicts: [],
  });
  assert.ok(!blocked.some((s) => s.id === 'plan-today'));
  assert.ok(blocked.some((s) => s.id === 'adjust-week'));

  const eventDay = today.buildPromptStarters({
    mode: 'cycling',
    todayStr: '2026-06-15',
    todayEntries: [{ id: 20, date: '2026-06-15', kind: 'event', workout_type: 'Cycling Event', title: 'Saturday Club Ride' }],
    recentActivity: null,
    nextRace: null,
    conflicts: [],
  });
  assert.ok(eventDay.some((s) => s.id === 'today-event' && s.draft.includes('Saturday Club Ride')));
  assert.ok(!eventDay.some((s) => s.id === 'plan-today'));
  assert.equal(
    today.findNextPlannedSession(
      [{ id: 21, date: '2026-06-16', kind: 'event', workout_type: 'Cycling Event', title: 'Gran Fondo' }],
      '2026-06-15',
    )?.id,
    21,
  );
});

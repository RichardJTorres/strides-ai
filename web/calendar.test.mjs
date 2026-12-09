import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';

// The calendar's write behaviour is tested through the pure helpers in entryOps.ts: what a move
// does to the plan, what a drag sends, what each form saves, and what accepting a block changes.
const source = readFileSync(new URL('./src/pages/calendar/entryOps.ts', import.meta.url), 'utf8')
  .replace(/import type[^\n]*\n/, '');
const compiled = ts.transpile(source, { module: ts.ModuleKind.ES2022 });
const ops = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

const ride = { id: 1, date: 'A', kind: 'workout', workout_type: 'Indoor Ride', structure: { blocks: [{ kind: 'freeride', duration_s: 600 }] } };
const run = { id: 2, date: 'B', kind: 'workout', workout_type: 'Easy Run' };
const race = { id: 3, date: 'B', kind: 'race', workout_type: 'Running Race', title: 'Fall 10K' };

test('a move puts the entry on the target day beside what is already there', () => {
  const plan = ops.applyMove({ A: [ride], B: [run, race] }, 1, 'B');
  assert.equal(plan.A, undefined); // the emptied day disappears
  assert.deepEqual(plan.B.map(e => e.id), [1, 2, 3]); // nothing displaced, order by id
  assert.equal(plan.B[0].date, 'B');
  assert.equal(plan.B[0].structure, ride.structure); // the rest of the entry is untouched
});

test('moving to the same day or an unknown entry changes nothing', () => {
  const plan = { A: [ride] };
  assert.equal(ops.applyMove(plan, 1, 'A'), plan);
  assert.equal(ops.applyMove(plan, 99, 'B'), plan);
});

test('a drag is a date-only patch', () => {
  assert.deepEqual(ops.datePatch('2026-10-30'), { date: '2026-10-30' });
});

test('the server reason is shown for a refused write, else the fallback', async () => {
  const res = body => ({ json: async () => body });
  assert.equal(await ops.failureMessage(res({ detail: 'Already has a run' }), 'x'), 'Already has a run');
  assert.equal(await ops.failureMessage(res({}), 'fallback'), 'fallback');
  assert.equal(await ops.failureMessage({ json: async () => { throw new Error(); } }, 'fallback'), 'fallback');
  assert.equal(await ops.failureMessage(undefined, 'fallback'), 'fallback');
});

const form = (over = {}) => ({
  workout_type: 'Indoor Ride', title: '', sport: 'run', goal_time: '', priority: '',
  result_activity_id: '', description: '', distance: '', elevation: '', duration_min: '60',
  intensity: 'easy', route_url: '', clear_structure: false, ...over,
});
const ctx = (over = {}) => ({
  existing: null, kmFromInput: v => (v ? Number(v) : null), mFromInput: v => (v ? Number(v) : null),
  routeCapable: t => t === 'Indoor Ride', noDistance: t => t === 'Yoga', keepsStructure: t => t === 'Indoor Ride', ...over,
});

test('editing a workout keeps its structure unless the athlete removes it', () => {
  const kept = ops.buildEntryBody('workout', 'D', form(), ctx({ existing: ride }));
  assert.equal('structure' in kept, false); // a patch that omits it leaves it alone
  assert.equal('duration_min' in kept, false); // the structure decides the duration
  const cleared = ops.buildEntryBody('workout', 'D', form({ clear_structure: true, duration_min: '30' }), ctx({ existing: ride }));
  assert.equal(cleared.structure, null);
  assert.equal(cleared.duration_min, 30);
});

test('creating sends kind and date; editing does not', () => {
  const created = ops.buildEntryBody('workout', '2026-10-30', form({ route_url: 'https://strava.com/routes/2' }), ctx());
  assert.equal(created.kind, 'workout');
  assert.equal(created.date, '2026-10-30');
  assert.equal(created.route_url, 'https://strava.com/routes/2');
  const edited = ops.buildEntryBody('workout', 'D', form(), ctx({ existing: run }));
  assert.equal('kind' in edited, false);
  assert.equal('date' in edited, false);
});

test('a race form saves name, sport, goal and priority', () => {
  const body = ops.buildEntryBody('race', 'D', form({
    title: 'Fall Half', sport: 'run', goal_time: '1:45:00', priority: 'A', distance: '21.1',
    route_url: 'https://strava.com/routes/9',
  }), ctx());
  assert.deepEqual(
    [body.kind, body.title, body.sport, body.goal_time_s, body.priority, body.distance_km],
    ['race', 'Fall Half', 'run', 6300, 'A', 21.1],
  );
  assert.equal(body.route_url, 'https://strava.com/routes/9');
});

test('an unparseable goal time is kept as text, never dropped', () => {
  const body = ops.buildEntryBody('race', 'D', form({ goal_time: 'sub 4' }), ctx());
  assert.equal(body.goal_time_s, null);
  assert.equal(body.goal_text, 'sub 4');
  assert.equal(ops.parseGoalTime('3:30:00'), 12600);
  assert.equal(ops.parseGoalTime('45:00'), 2700);
  assert.equal(ops.parseGoalTime('1:75:00'), null);
  assert.equal(ops.formatGoalTime(6300), '1:45:00');
  assert.equal(ops.formatGoalTime(2700), '45:00');
});

test('a race result link is only sent when editing', () => {
  const create = ops.buildEntryBody('race', 'D', form({ result_activity_id: '7' }), ctx());
  assert.equal('result_activity_id' in create, false);
  const edit = ops.buildEntryBody('race', 'D', form({ result_activity_id: '7' }), ctx({ existing: race }));
  assert.equal(edit.result_activity_id, 7);
  assert.equal(ops.buildEntryBody('race', 'D', form(), ctx({ existing: race })).result_activity_id, null);
});

test('an event form saves name, sport, priority, measurements, duration, intensity and route', () => {
  const body = ops.buildEntryBody('event', 'D', form({
    title: 'Saturday Club Ride', sport: 'ride', priority: 'B', distance: '85', elevation: '900',
    duration_min: '180', intensity: 'moderate', route_url: 'https://ridewithgps.com/routes/5',
    description: 'Fast pace',
  }), ctx());
  assert.deepEqual(body, {
    kind: 'event', date: 'D', title: 'Saturday Club Ride', sport: 'ride', priority: 'B',
    distance_km: 85, elevation_m: 900, duration_min: 180, intensity: 'moderate',
    route_url: 'https://ridewithgps.com/routes/5', notes: 'Fast pace',
  });
  const otherSport = ops.buildEntryBody('event', 'D', form({
    title: '', sport: 'other', priority: '', duration_min: '', intensity: '',
    route_url: 'https://ridewithgps.com/routes/5',
  }), ctx());
  assert.equal(otherSport.title, 'Event');
  assert.equal(otherSport.route_url, null);
  assert.equal(otherSport.priority, null);
  assert.equal(otherSport.duration_min, null);
  assert.equal(otherSport.intensity, null);
});

test('travel and rest entries save only their label and notes', () => {
  assert.deepEqual(ops.buildEntryBody('travel', 'D', form({ title: 'Flight', description: ' hotel ' }), ctx()),
    { kind: 'travel', date: 'D', title: 'Flight', notes: 'hotel' });
  assert.deepEqual(ops.buildEntryBody('rest', 'D', form(), ctx()), { kind: 'rest', date: 'D', notes: null });
});

test('accepting a block replaces only the workouts in range, in one change set', () => {
  const plan = {
    '2026-11-02': [
      { id: 1, kind: 'workout', date: '2026-11-02', workout_type: 'Easy Run' },
      { id: 2, kind: 'race', date: '2026-11-02' },
      { id: 5, kind: 'event', date: '2026-11-02', title: 'Group Ride' },
    ],
    '2026-11-03': [{ id: 3, kind: 'rest', date: '2026-11-03' }],
    '2026-11-20': [{ id: 4, kind: 'workout', date: '2026-11-20' }], // outside the range
  };
  const generated = [{ date: '2026-11-02', workout_type: 'Tempo Run' }];
  const range = { start: '2026-11-01', end: '2026-11-10' };
  const replace = ops.generationOps(generated, plan, range, 'replace');
  assert.deepEqual(replace.replaced.map(e => e.id), [1]);
  assert.deepEqual(replace.ops, [{ op: 'delete', id: 1 }, { op: 'create', date: '2026-11-02', workout_type: 'Tempo Run' }]);
  const append = ops.generationOps(generated, plan, range, 'append');
  assert.deepEqual(append.replaced, []);
  assert.deepEqual(append.ops.map(o => o.op), ['create']);
});

test('each accept attempt gets its own idempotency key', () => {
  assert.notEqual(ops.newRequestId(), ops.newRequestId());
});

// ── Travel blocks ───────────────────────────────────────────────────────────────

test('a travel block covers every day, across month, year and clock changes', () => {
  assert.deepEqual(ops.travelDays('2026-12-30', '2027-01-02').days,
    ['2026-12-30', '2026-12-31', '2027-01-01', '2027-01-02']);
  assert.deepEqual(ops.travelDays('2027-03-13', '2027-03-15').days, ['2027-03-13', '2027-03-14', '2027-03-15']);
  assert.deepEqual(ops.travelDays('2026-12-30', '2026-12-30').days, ['2026-12-30']);
});

test('a travel block refuses a bad, backwards or absurdly long range', () => {
  for (const [start, end] of [['2026-12-10', ''], ['2026-12-10', '20266-12-12'], ['2026-12-10', '2026-12-09'], ['2026-12-10', '2036-12-12']]) {
    const result = ops.travelDays(start, end);
    assert.deepEqual(result.days, []);
    assert.ok(result.error, `${start}..${end}`);
  }
  assert.equal(ops.travelDays('2027-01-01', '2028-01-01').days.length, ops.MAX_TRAVEL_DAYS);
  assert.ok(ops.travelDays('2027-01-01', '2028-01-02').error);
});

const trip = (id, date, title) => ({ id, date, kind: 'travel', workout_type: 'Travel', title });

test('travel writes one entry per day and never doubles a day that already has that label', () => {
  const plan = { '2026-12-20': [trip(1, '2026-12-20', 'Japan')], '2026-12-21': [trip(2, '2026-12-21', 'Flight')] };
  const made = ops.travelOps(['2026-12-20', '2026-12-21', '2026-12-22'], { title: ' Japan ', notes: '  ' }, plan);
  assert.deepEqual(made, [
    { op: 'create', kind: 'travel', date: '2026-12-21', title: 'Japan', notes: null },
    { op: 'create', kind: 'travel', date: '2026-12-22', title: 'Japan', notes: null },
  ]);
  // No label is a label too: the stored null matches the empty field.
  assert.deepEqual(ops.travelOps(['A'], { title: '', notes: 'x' }, { A: [trip(3, 'A', null)] }), []);
});

test('removing travel deletes only the travel entries on the chosen days', () => {
  const plan = { A: [trip(1, 'A', 'x'), run], B: [race], C: [trip(4, 'C', 'x')] };
  assert.deepEqual(ops.deleteOps(ops.travelEntriesOn(plan, ['A', 'B'])), [{ op: 'delete', id: 1 }]);
});

test('a removal names every label it would take', () => {
  const entries = [trip(1, 'A', 'Japan'), trip(2, 'B', 'Japan'), trip(3, 'B', 'Flight'), trip(4, 'C', null)];
  assert.equal(ops.travelSummary(entries), 'Japan ×2, Flight, no label');
});

test('blocking and unblocking days leaves other blocked days alone', () => {
  assert.deepEqual(ops.withBlocked(['A', 'Z'], ['A', 'B'], true), ['Z', 'A', 'B']);
  assert.deepEqual(ops.withBlocked(['A', 'Z'], ['A', 'B'], false), ['Z']);
});

// ── "What if" ───────────────────────────────────────────────────────────────────

test('what if evaluates the same body Save would send: a create for a new entry', () => {
  const body = ops.buildEntryBody('workout', '2026-10-30', form({ workout_type: 'Strength', duration_min: '45' }), ctx());
  const [op, ...rest] = ops.whatIfOps(null, body);
  assert.equal(rest.length, 0);
  assert.deepEqual([op.op, op.kind, op.date, op.workout_type, op.duration_min], ['create', 'workout', '2026-10-30', 'Strength', 45]);
  assert.equal('id' in op, false);
});

test('what if on an edit is an update patch with the entry id, and no kind or date', () => {
  const body = ops.buildEntryBody('workout', 'D', form({ workout_type: 'Easy Run', duration_min: '30' }), ctx({ existing: run }));
  const [op] = ops.whatIfOps(run, body);
  assert.deepEqual([op.op, op.id, op.workout_type, op.duration_min], ['update', 2, 'Easy Run', 30]);
  assert.equal('kind' in op, false);
  assert.equal('date' in op, false);
});

test('apply sends the evaluated ops, or the coach alternative that replaces them', () => {
  const mine = [{ op: 'create', kind: 'workout', date: 'D', workout_type: 'Strength' }];
  const alternative = [{ op: 'create', kind: 'workout', date: 'E', workout_type: 'Strength' }, { op: 'update', id: 2, date: 'F' }];
  const coach = { verdict: 'caution', suggestion: { ops: alternative } };
  assert.equal(ops.chosenOps(mine, coach, 'mine'), mine);
  assert.equal(ops.chosenOps(mine, coach, 'coach'), alternative);
  // No suggestion (or no coach at all) offers nothing to send for "coach".
  assert.deepEqual(ops.chosenOps(mine, { verdict: 'fine', suggestion: null }, 'coach'), []);
  assert.deepEqual(ops.chosenOps(mine, null, 'coach'), []);
});

test('a what-if result is only valid for the ops it was computed from', () => {
  const a = [{ op: 'create', date: 'D', workout_type: 'Strength', duration_min: 45 }];
  const same = [{ op: 'create', date: 'D', workout_type: 'Strength', duration_min: 45 }];
  const longer = [{ op: 'create', date: 'D', workout_type: 'Strength', duration_min: 60 }];
  assert.equal(ops.opsKey(a), ops.opsKey(same));
  assert.notEqual(ops.opsKey(a), ops.opsKey(longer));
});

import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import ts from 'typescript';

const loadTs = async (rel) => {
  const source = readFileSync(new URL(rel, import.meta.url), 'utf8');
  const compiled = ts.transpile(source, { module: ts.ModuleKind.ES2022 });
  return import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);
};

const s = await loadTs('./src/pages/activityStreams.ts');
const u = await loadTs('./src/units.ts');

test('formatElapsed formats seconds as m:ss and h:mm:ss', () => {
  assert.equal(s.formatElapsed(0), '0:00');
  assert.equal(s.formatElapsed(65), '1:05');
  assert.equal(s.formatElapsed(3661), '1:01:01');
  assert.equal(s.formatElapsed(-10), '0:00');
});

test('defaultActiveChannels picks primary output, HR, and altitude backdrop', () => {
  assert.deepEqual(
    s.defaultActiveChannels(['pace', 'hr', 'altitude', 'cadence']),
    ['pace', 'hr', 'altitude'],
  );
  // Cycling with power prioritizes watts over speed.
  assert.deepEqual(
    s.defaultActiveChannels(['speed', 'hr', 'watts', 'altitude', 'cadence']),
    ['watts', 'hr', 'altitude'],
  );
  // Cycling without power falls back to speed.
  assert.deepEqual(
    s.defaultActiveChannels(['speed', 'hr', 'cadence']),
    ['speed', 'hr'],
  );
  assert.deepEqual(s.defaultActiveChannels(['cadence']), ['cadence']);
  assert.deepEqual(s.defaultActiveChannels([]), []);
});

test('shapeStreamPoints converts SI points in metric and imperial and filters stalled paces', () => {
  const pts = [
    {
      time_s: 60,
      distance_m: 1609.344,
      velocity_m_s: 3.33,
      pace_s_per_km: 300.0,
      hr: 152,
      altitude_m: 100.0,
      cadence: 176,
      watts: null,
    },
    {
      time_s: 120,
      distance_m: 1620.0,
      velocity_m_s: 0.6,
      pace_s_per_km: 1666.7, // slower than 20:00/km -> omitted from pace plot
      hr: 118,
      altitude_m: 100.0,
      cadence: null,
      watts: null,
    },
  ];

  const metric = s.shapeStreamPoints(pts, (v, q) => u.convert(v, q, 'metric'));
  assert.equal(metric[0].distance, 1.61);
  assert.equal(metric[0].pace, 300.0);
  assert.equal(metric[0].altitude, 100);
  assert.equal(metric[1].pace, null);

  const imperial = s.shapeStreamPoints(pts, (v, q) => u.convert(v, q, 'imperial'));
  assert.equal(imperial[0].distance, 1.0);
  assert.ok(imperial[0].pace > 480 && imperial[0].pace < 485); // 5:00/km -> ~8:03/mi
  assert.equal(imperial[0].altitude, 328);
});

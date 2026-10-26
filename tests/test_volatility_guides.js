const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '..', 'app', 'static', 'app.js'), 'utf8');
const context = {Date, document: {addEventListener() {}}, getComputedStyle: () => ({getPropertyValue: () => ''})};
vm.createContext(context);
vm.runInContext(source, context);

test('volatility guides use complete finite daily values and calendar-time linear trend', () => {
  const days = [
    {t: 1_760_000_000, complete: true, rv: 1},
    {t: 1_760_086_400, complete: true, rv: 2},
    {t: 1_760_043_200, complete: false, rv: 100},
    {t: 1_760_172_800, complete: true, rv: 3},
    {t: 1_760_259_200, complete: true, rv: null},
  ];

  const guides = context.volatilityGuides(days);

  assert.equal(guides.mean, 2);
  assert.equal(guides.x.length, 3);
  assert.deepEqual(Array.from(guides.average), [2, 2, 2]);
  assert.deepEqual(Array.from(guides.trend), [1, 2, 3]);
});

test('volatility trend is unavailable for fewer than two valid days', () => {
  const guides = context.volatilityGuides([{t: 1_760_000_000, complete: true, rv: 2}]);

  assert.equal(guides.mean, 2);
  assert.deepEqual(Array.from(guides.trend), []);
});

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '..', 'app', 'static', 'app.js'), 'utf8');
const context = {document: {addEventListener() {}}, Date};
vm.createContext(context);
vm.runInContext(source, context);

test('aggregated hourly equity keeps adjacent points connected and splits true gaps', () => {
  const points = [
    {t: 3600, value: 300, cash: 100, drawdown: 0},
    {t: 7200, value: 298, cash: 120, drawdown: -2 / 3},
    {t: 18000, value: 295, cash: 150, drawdown: -5 / 3},
  ];
  const series = context.equitySeries(points, 3600);
  assert.deepEqual(Array.from(series.value), [300, 298, null, 295]);
  assert.deepEqual(Array.from(series.cash), [100, 120, null, 150]);
  assert.deepEqual(Array.from(series.drawdown), [0, -2 / 3, null, -5 / 3]);
  assert.equal(series.xs.length, 4);
});

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const root = path.join(__dirname, '..');
const researchSource = fs.readFileSync(path.join(root, 'app', 'static', 'research.js'), 'utf8');
const appSource = fs.readFileSync(path.join(root, 'app', 'static', 'app.js'), 'utf8');

function makeResearchContext(values) {
  const nodes = Object.fromEntries(Object.entries(values).map(([id, value]) => [id, {value, checked: false}]));
  const context = {nodeMap: nodes, document: {addEventListener() {}, getElementById: id => nodes[id]},
  };
  vm.createContext(context);
  vm.runInContext(researchSource, context);
  vm.runInContext("$=id=>nodeMap[id]||{checked:false,value:'',textContent:''};getForm=()=>({mode:'arithmetic',fee_pct:0.1,taker_fee_pct:0.1,slippage_bps:0,trailing_up:false});markResearchStale=()=>{}", context);
  context.commitTestPeriod();
  return context;
}

test('research payload takes its period from the dedicated optimization controls', () => {
  const context = makeResearchContext({start: '2025-08-01', end: '2025-09-01', testStart: '2026-01-01', testEnd: '2026-02-01'});
  const payload = context.researchPayload();
  assert.equal(payload.start, '2026-01-01');
  assert.equal(payload.end, '2026-02-01');
});

test('invalid optimization period is rejected before starting a research request', () => {
  const context = makeResearchContext({start: '2025-08-01', end: '2025-09-01', testStart: '2026-02-01', testEnd: '2026-01-01'});
  assert.throws(() => context.researchPayload(), /начало и конец периода тестирования/i);
});

test('chart requests retain their independent chart date range', () => {
  const nodes = {start: {value: '2025-08-01'}, end: {value: '2025-09-01'}, fee: {value: '0.1'}};
  const context = {document: {addEventListener() {}, getElementById: id => nodes[id]}, Date, URLSearchParams};
  vm.createContext(context);
  vm.runInContext(appSource, context);
  vm.runInContext("state.profile={id:'binance:BTCUSDT'};", context);
  const query = new URLSearchParams(context.params().toString());
  assert.equal(query.get('start'), '2025-08-01');
  assert.equal(query.get('end'), '2025-09-01');
});

test('chart exposes duration presets instead of manual date controls', () => {
  const html = fs.readFileSync(path.join(root, 'app', 'static', 'index.html'), 'utf8');
  const chart = html.slice(html.indexOf('class="panel chart-panel"'), html.indexOf('id="equityPane"'));
  assert.doesNotMatch(chart, /type="date"|id="applyDates"/);
  assert.match(chart, /id="start" type="hidden"/);
  assert.match(chart, /id="end" type="hidden"/);
  for (const days of ['7', '30', '90', '180', '365', 'all']) assert.match(chart, new RegExp(`data-days="${days}"`));
});

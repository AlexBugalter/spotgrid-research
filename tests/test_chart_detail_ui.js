const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '..', 'app', 'static', 'app.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '..', 'app', 'static', 'index.html'), 'utf8');

test('chart script changes are cache-busted in the served page', () => {
  assert.match(html, /src="\/app\.js\?v=\d+"/);
  assert.match(html, /src="\/research\.js\?v=\d+"/);
  assert.match(html, /src="\/trading_price\.js\?v=\d+"/);
});

function setup(view) {
  const requests = [];
  const nodes = {
    priceChart: {_fullLayout: {xaxis: {range: null}}},
    equityChart: {_fullLayout: {xaxis: {range: null}}},
    drawdownChart: {_fullLayout: {xaxis: {range: null}}},
  };
  const context = {
    Date,
    window: {},
    document: {addEventListener() {}, getElementById: id => nodes[id]},
    Plotly: {relayout() {}},
    setTimeout(callback) { callback(); return 1; },
    clearTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(source, context);
  context.chartRequests = requests;
  vm.runInContext(`
    state.view = ${JSON.stringify(view)};
    state.interval = '5m';
    loadView = range => chartRequests.push(range);
  `, context);
  return context;
}

test('a delayed programmatic peer-range event cannot restore a stale viewport', () => {
  const context = setup({start: 1000, end: 9000, requested_seconds: 300});
  const initial = [new Date(3000000).toISOString(), new Date(6000000).toISOString()];
  vm.runInContext('state.chartRange = ' + JSON.stringify(initial), context);
  context.chartRangeChanged({...rangeEvent(2000, 5000), 'meta.spotgridRangeSync': true});
  assert.deepEqual(JSON.parse(vm.runInContext('JSON.stringify(state.chartRange)', context)), initial);
});

function rangeEvent(start, end) {
  return {'xaxis.range[0]': new Date(start * 1000).toISOString(),
    'xaxis.range[1]': new Date(end * 1000).toISOString()};
}

const START = 1_760_000_000;
const END = START + 365 * 86400;

test('zooming an aggregated M5 overview requests exact candles for the visible window', () => {
  const context = setup({start: START, end: END, window_start: START, window_end: END,
    base_seconds: 60, requested_seconds: 300, display_seconds: 14400, aggregated: true});
  const left = START + 40 * 86400;
  const right = left + 2 * 86400;

  context.chartRangeChanged(rangeEvent(left, right));

  assert.equal(JSON.stringify(context.chartRequests), JSON.stringify([{start: left, end: right}]));
});

test('zooming beyond the 7000 requested-candle budget does not start an oversized request', () => {
  const context = setup({start: START, end: END, window_start: START, window_end: END,
    base_seconds: 60, requested_seconds: 300, display_seconds: 14400, aggregated: true});

  context.chartRangeChanged(rangeEvent(START, START + 40 * 86400));

  assert.equal(context.chartRequests.length, 0);
});

test('a relayout from the previous timeframe cannot request its old candle interval', () => {
  const context = setup({start: START, end: END, window_start: START, window_end: END,
    base_seconds: 60, requested_seconds: 300, display_seconds: 14400, aggregated: true});
  vm.runInContext("state.interval = '15m'", context);

  context.chartRangeChanged(rangeEvent(START + 86400, START + 2 * 86400));

  assert.equal(context.chartRequests.length, 0);
});

test('panning outside an exact detail window requests the newly visible interval', () => {
  const loadedStart = START + 40 * 86400;
  const context = setup({start: START, end: END, window_start: loadedStart,
    window_end: loadedStart + 2 * 86400, base_seconds: 60,
    requested_seconds: 300, display_seconds: 300, aggregated: false});
  const left = loadedStart + 3 * 86400;
  const right = left + 86400;

  context.chartRangeChanged(rangeEvent(left, right));

  assert.equal(JSON.stringify(context.chartRequests), JSON.stringify([{start: left, end: right}]));
});

test('candlestick hover popup is hidden while hover events remain available for the OHLC readout', () => {
  const candleStart = source.indexOf("type:'candlestick',");
  const candleTrace = source.slice(candleStart, source.indexOf("name:'Цена'", candleStart));
  assert.ok(candleStart >= 0, 'candlestick trace should exist');
  assert.match(candleTrace, /hoverinfo:'none'/);
});

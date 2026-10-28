const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const root = path.join(__dirname, '..');
const priceSource = fs.readFileSync(path.join(root, 'app', 'static', 'trading_price.js'), 'utf8');
const appSource = fs.readFileSync(path.join(root, 'app', 'static', 'app.js'), 'utf8');

test('price chart keeps every source candle and limits only the initial viewport', () => {
  const bars = Array.from({length: 10_000}, (_, i) => ({t: 1_700_000_000 + i * 60, seconds: 60, open: i + 1, high: i + 2, low: i, close: i + 1.5}));
  const received = {candles: null, range: null};
  const fakePrice = {
    chart: {applyOptions() {}},
    series: {setData(rows) {received.candles = rows;}},
    markers: {setMarkers() {}},
    source: null,
    syncing: false,
  };
  const nodes = {candleReadout: {classList: {add() {}}}, chartJumpDate: {value: ''}};
  const context = {
    document: {getElementById: id => nodes[id]},
    state: {chartRange: null},
    css: () => '#fff',
    iso: t => new Date(t * 1000).toISOString(),
    chartDefaultRange: () => ['2000-01-01', '2001-01-01'],
  };
  vm.createContext(context);
  vm.runInContext(priceSource, context);
  context.fakePrice = fakePrice;
  context.received = received;
  vm.runInContext('ensureTradingPrice=()=>fakePrice;syncTradingPriceRange=range=>{received.range=range};updateCandleReadout=()=>{};tradingMarkers=()=>[];updateTradingZones=()=>{};', context);
  context.renderPriceLightweight({}, bars);
  assert.equal(received.candles.length, bars.length);
  assert.equal(JSON.stringify(received.candles[8999]), JSON.stringify({time: bars[8999].t, open: bars[8999].open, high: bars[8999].high, low: bars[8999].low, close: bars[8999].close}));
  assert.equal(received.range[0], new Date(bars[8500].t * 1000).toISOString());
  assert.equal(received.range[1], new Date((bars.at(-1).t + 60) * 1000).toISOString());
});

test('equity sampling retains drawdown extremes across a long history', () => {
  const context = {document: {addEventListener() {}}, Date};
  vm.createContext(context);
  vm.runInContext(appSource, context);
  const points = Array.from({length: 100_000}, (_, i) => ({t: i * 60, value: 300, cash: 100, drawdown: -1}));
  points[43_211].value = 180;
  points[43_211].drawdown = -40;
  const sampled = context.sampledEquityPoints(points, 60);
  assert.ok(sampled.length < 10_000);
  assert.ok(sampled.includes(points[43_211]));
  assert.equal(sampled[0], points[0]);
  assert.equal(sampled.at(-1), points.at(-1));
});

test('date navigation chooses the nearest actual candle across a gap', () => {
  const context = {};
  vm.createContext(context);
  vm.runInContext(priceSource, context);
  const bars = [{t: 100}, {t: 160}, {t: 220}, {t: 700}, {t: 760}];
  assert.equal(context.nearestTradingCandle(bars, 680), 3);
  assert.equal(context.nearestTradingCandle(bars, 350), 2);
  assert.equal(context.nearestTradingCandle(bars, 10), 0);
  assert.equal(context.nearestTradingCandle(bars, 900), 4);
});

test('Home, End and date jump preserve visible width and stay in history', () => {
  const context = {};
  vm.createContext(context);
  vm.runInContext(priceSource, context);
  assert.equal(JSON.stringify(context.tradingNavigationRange(10_000, 800, 'start', 300)), JSON.stringify({from: 0, to: 300}));
  assert.equal(JSON.stringify(context.tradingNavigationRange(10_000, 800, 'end', 300)), JSON.stringify({from: 9707, to: 10007}));
  assert.equal(JSON.stringify(context.tradingNavigationRange(10_000, 800, 'center', 300)), JSON.stringify({from: 650, to: 950}));
  assert.equal(JSON.stringify(context.tradingNavigationRange(100, 0, 'center', 300)), JSON.stringify({from: 0, to: 100}));
});

test('chart navigation moves without changing the selected candle interval', () => {
  const bars = Array.from({length: 1000}, (_, i) => ({t: 1_700_000_000 + i * 60, seconds: 60}));
  const input = {value: new Date(bars[250].t * 1000).toISOString().slice(0, 16)};
  const moves = [];
  const fakePrice = {chart: {timeScale: () => ({getVisibleLogicalRange: () => ({from: 500, to: 600}), setVisibleLogicalRange: range => moves.push(range)})}};
  const context = {
    chartView: () => ({candles: bars}),
    document: {getElementById: id => id === 'chartJumpDate' ? input : {focus() {}}},
    toast: message => {throw Error(message);},
  };
  vm.createContext(context);
  vm.runInContext(priceSource, context);
  context.fakePrice = fakePrice;
  vm.runInContext('priceTV=fakePrice', context);
  assert.equal(context.jumpTradingPrice('center'), true);
  assert.equal(JSON.stringify(moves[0]), JSON.stringify({from: 200, to: 300}));
  assert.equal(context.jumpTradingPrice('start'), true);
  assert.equal(JSON.stringify(moves[1]), JSON.stringify({from: 0, to: 100}));
  assert.equal(context.jumpTradingPrice('end'), true);
  assert.equal(JSON.stringify(moves[2]), JSON.stringify({from: 907, to: 1007}));
});

test('Home and End keys work after the price chart receives focus', () => {
  const listeners = {}, moves = [];
  const bars = Array.from({length: 1000}, (_, i) => ({t: 1_700_000_000 + i * 60, seconds: 60}));
  const scale = {getVisibleLogicalRange: () => ({from: 500, to: 600}), setVisibleLogicalRange: range => moves.push(range), subscribeVisibleTimeRangeChange() {}};
  const chart = {addSeries: () => ({}), timeScale: () => scale, subscribeCrosshairMove() {}};
  const node = {addEventListener: (name, callback) => {listeners[name] = callback;}, appendChild() {}, focus() {}};
  const input = {value: '', addEventListener() {}};
  const controls = {priceChart: node, chartJumpDate: input, chartJumpGo: {}, chartGoStart: {}, chartGoEnd: {}};
  const context = {
    chartView: () => ({candles: bars}),
    document: {getElementById: id => controls[id], createElementNS: () => ({setAttribute() {}, addEventListener() {}})},
    window: {LightweightCharts: {createChart: () => chart, CrosshairMode: {Normal: 0}, CandlestickSeries: {}, createSeriesMarkers: () => ({})}},
    css: () => '#fff',
    toast: message => {throw Error(message);},
  };
  vm.createContext(context);
  vm.runInContext(priceSource, context);
  context.ensureTradingPrice();
  const event = key => ({key, target: {closest: () => null}, preventDefault() {}});
  listeners.keydown(event('Home'));
  listeners.keydown(event('End'));
  assert.equal(JSON.stringify(moves), JSON.stringify([{from: 0, to: 100}, {from: 907, to: 1007}]));
});

test('chart keeps a visible TradingView attribution link outside the plot', () => {
  const html = fs.readFileSync(path.join(root, 'app', 'static', 'index.html'), 'utf8');
  assert.match(priceSource, /attributionLogo:false/);
  assert.match(html, /href="https:\/\/www\.tradingview\.com\/"[^>]*>TradingView Lightweight Charts™/);
  assert.match(html, /id="chartJumpDate"/);
  assert.match(html, /id="priceChart"[^>]*tabindex="0"/);
});

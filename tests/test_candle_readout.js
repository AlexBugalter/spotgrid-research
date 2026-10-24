const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '..', 'app', 'static', 'app.js'), 'utf8');
const nodes = {candleReadout: {classList: {add() {}, remove() {}}}, candleTitle: {textContent: ''}, candleValues: {innerHTML: ''}};
const context = {Date, document: {addEventListener() {}, getElementById: id => nodes[id]}, getComputedStyle: () => ({getPropertyValue: () => ''})};
vm.createContext(context);
vm.runInContext(source, context);

test('candle delta reports signed absolute and percentage change from previous close', () => {
  const positive = context.candleDelta({close: 105}, {close: 100});
  const negative = context.candleDelta({close: 95}, {close: 100});
  assert.equal(positive.absolute, 5);
  assert.equal(positive.percent, 5);
  assert.equal(negative.absolute, -5);
  assert.equal(negative.percent, -5);
});

test('first candle and zero previous close have no calculated change', () => {
  assert.equal(context.candleDelta({close: 100}, null), null);
  assert.equal(context.candleDelta({close: 100}, {close: 0}), null);
});

test('readout shows hovered OHLCV data and leaves missing volume unavailable', () => {
  vm.runInContext("state.profile={venue:'binance',symbol:'XRPUSDT',base_asset:'XRP',quote_asset:'USDT'};state.interval='1m';", context);
  const bars = [{t: 1_760_000_000, open: 1.2, high: 1.3, low: 1.1, close: 1.25, volume: 10},
    {t: 1_760_000_060, open: 1.25, high: 1.4, low: 1.2, close: 1.3, volume: null}];
  context.updateCandleReadout(bars, 1);
  assert.match(nodes.candleTitle.textContent, /XRPUSDT · 1 мин · Binance/);
  assert.match(nodes.candleValues.innerHTML, /<b>O<\/b>/);
  assert.match(nodes.candleValues.innerHTML, /<b>H<\/b>/);
  assert.match(nodes.candleValues.innerHTML, /<b>L<\/b>/);
  assert.match(nodes.candleValues.innerHTML, /<b>C<\/b>/);
  assert.match(nodes.candleValues.innerHTML, /<b>V<\/b> —/);
  assert.match(nodes.candleValues.innerHTML, /\+4,00%/);
});

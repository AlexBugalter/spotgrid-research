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
    $: () => ({classList:{add() {}}}),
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
  vm.runInContext('ensureTradingPrice=()=>fakePrice;syncTradingPriceRange=range=>{received.range=range};updateCandleReadout=()=>{};tradingMarkers=()=>[];updateTradingZones=()=>{};renderTradingPanes=()=>{};setTradingMeasure=()=>{};loadTradingDrawings=()=>{};updateTradingOutside=()=>{};', context);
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
  const scale = {getVisibleLogicalRange: () => ({from: 500, to: 600}), setVisibleLogicalRange: range => moves.push(range), subscribeVisibleTimeRangeChange() {},subscribeSizeChange() {}};
  const chart = {addSeries: () => ({}), timeScale: () => scale, subscribeCrosshairMove() {},subscribeClick() {},panes:()=>[{getHTMLElement:()=>null}]};
  const classList={add() {},remove() {}};
  const node = {classList,addEventListener: (name, callback) => {listeners[name] = callback;}, appendChild() {}, focus() {}};
  const input = {value: '', addEventListener() {}};
  const controls = {priceChart: node, chartJumpDate: input, chartJumpGo: {}, chartGoStart: {}, chartGoEnd: {}};
  const context = {
    chartView: () => ({candles: bars}),
    $: id => controls[id]||{classList},
    ResizeObserver: class {},
    drawPrice() {},
    bindTradingDrawings() {},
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

test('volume retains zero and leaves missing observations blank', () => {
  const context = {};
  vm.createContext(context);
  vm.runInContext(priceSource, context);
  const bars = [{t:1,volume:null},{t:2,open:4,close:5,volume:0},{t:3,open:5,close:4,volume:12}];
  assert.deepEqual(JSON.parse(JSON.stringify(context.tradingVolumeRows(bars,'up','down'))),
    [{time:1},{time:2,value:0,color:'up'},{time:3,value:12,color:'down'}]);
});

test('accounting points line up with their candle opens and preserve actual gaps', () => {
  const context = {sampledEquityPoints: points=>points};
  vm.createContext(context);
  vm.runInContext(priceSource, context);
  const points=[{t:120,value:5},{t:180,value:6},{t:360,value:7}];
  assert.deepEqual(Array.from(context.tradingEquityRows(points,60),row=>row.time),[60,120,240,300]);
});

test('ruler measures directed price change and elapsed time in either direction', () => {
  const context = {};
  vm.createContext(context);
  vm.runInContext(priceSource, context);
  const span=context.tradingMeasurement({time:240,price:100,index:4},{time:60,price:85,index:1});
  assert.equal(span.delta,-15);
  assert.ok(Math.abs(span.percent+15)<1e-9);
  assert.equal(span.seconds,180);
  assert.equal(span.bars,3);
});

test('grid exits split at missing candles and track the worst closing deviation', () => {
  const context = {};
  vm.createContext(context);
  vm.runInContext(priceSource, context);
  const bars = [101, 112, 121, 115, 88, 110].map((close,index)=>({
    t:60*(index<3?index:index+1),seconds:60,close,
  }));
  const runs=context.tradingOutsideRuns(bars,[{start:0,end:500,lower:90,upper:110}]);
  assert.deepEqual(Array.from(runs,run=>[run.start,run.end,run.side]),[[60,180,'above'],[240,300,'above'],[300,360,'below']]);
  assert.ok(Math.abs(runs[0].deviation-10)<1e-8);
});

test('buy and hold uses the original entry through detail windows and respects blanks', () => {
  const context = {};
  vm.createContext(context);
  vm.runInContext(priceSource, context);
  const points=[{time:60},{time:120},{time:180}];
  const bars=[{t:120,close:30},{t:180,close:10}];
  const anchor={time:0,price:20,capital:500};
  assert.deepEqual(JSON.parse(JSON.stringify(context.tradingBenchmarkRows(points,bars,anchor))),
    [{time:60},{time:120,value:750},{time:180,value:250}]);
});

test('capital composition values the asset in quote currency and preserves negative balances', () => {
  const context={};
  vm.createContext(context);
  vm.runInContext(priceSource,context);
  const compute=context.tradingCapitalComposition;
  assert.deepEqual(JSON.parse(JSON.stringify(compute({value:400,cash:100}))),
    {asset:300,cash:100,assetPercent:75,cashPercent:25});
  assert.deepEqual(JSON.parse(JSON.stringify(compute({value:400,cash:-100}))),
    {asset:500,cash:-100,assetPercent:125,cashPercent:-25});
  assert.equal(compute({value:0,cash:100}),null);
  assert.equal(compute({value:400,cash:null}),null);
});

test('Fibonacci levels follow anchor direction and time cycles work in either click order', () => {
  const context={};
  vm.createContext(context);
  for(const file of ['chart_geometry.js','chart_drawings.js'])vm.runInContext(fs.readFileSync(path.join(root,'app','static',file),'utf8'),context);
  const rising=context.fibonacciPrices(100,200);
  const falling=context.fibonacciPrices(200,100);
  assert.equal(rising[0].price,200);
  assert.equal(rising.at(-1).price,100);
  assert.equal(falling[4].price,161.8);
  assert.deepEqual(Array.from(context.fibonacciTimes(30,20).slice(0,7),item=>item.time),[20,30,40,50,70,100,150]);
});

test('VWAP is anchored and skips candles without volume', () => {
  const context={tradingLowerBound:(bars,time)=>bars.findIndex(bar=>bar.t>=time)};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(root,'app','static','chart_geometry.js'),'utf8'),context);
  const bars=[{t:1,high:100,low:100,close:100,volume:500},{t:2,high:20,low:20,close:20,volume:1},
    {t:3,high:40,low:40,close:40,volume:null},{t:4,high:30,low:30,close:30,volume:3}];
  assert.deepEqual(JSON.parse(JSON.stringify(context.anchoredVwap(bars,2))),[{time:2,price:20},{time:4,price:27.5}]);
  assert.equal(context.validDrawingAnchors('long',[{price:100},{price:115},{price:93}]),true);
  assert.equal(context.validDrawingAnchors('short',[{price:100},{price:115},{price:93}]),false);
});

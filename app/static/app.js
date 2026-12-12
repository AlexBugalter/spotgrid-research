'use strict';
const $=id=>document.getElementById(id);
const state={profiles:[],profile:null,view:null,interval:'15m',tab:'history',page:0,vol:null,viewSeq:0,volSeq:0,preview:false,mode:'history',computed:null,resultId:null,chartRange:null,chartYRange:null,chartDetailTimer:null};
const num=(v,d=2)=>v===null||v===undefined||!Number.isFinite(Number(v))?'—':Number(v).toLocaleString('ru-RU',{minimumFractionDigits:d,maximumFractionDigits:d});
const utc=t=>new Date(t*1000).toISOString().slice(0,19).replace('T',' ');
const iso=t=>new Date(t*1000).toISOString();
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const css=k=>getComputedStyle(document.body).getPropertyValue(k).trim();
function pairLabel(p){return p.base_asset+'/'+p.quote_asset;}
function quoteAsset(){return state.profile?.quote_asset||'USDT';}
function quoteDigits(asset=quoteAsset()){return ['USDT','USDC','FDUSD','USD','EUR','TRY','BRL','PLN','ARS','RUB','AED'].includes(asset)?2:8;}
function money(v,asset=quoteAsset()){return num(v,quoteDigits(asset));}
function priceDigits(value){const x=Math.abs(Number(value));return quoteDigits()===8?8:x>=100?2:x>=1?4:x>=.001?6:x>=.000001?8:12;}
function priceNum(v){return num(v,priceDigits(v));}
function candleDelta(candle,previous){if(!candle||!previous)return null;const close=Number(candle.close),before=Number(previous.close);if(!Number.isFinite(close)||!Number.isFinite(before)||before===0)return null;return {absolute:close-before,percent:(close-before)/before*100};}
function volatilityGuides(days){const valid=(days||[]).filter(d=>d.complete&&d.rv!==null&&d.rv!==undefined&&Number.isFinite(Number(d.t))&&Number.isFinite(Number(d.rv))).sort((a,b)=>a.t-b.t);if(!valid.length)return {mean:null,x:[],average:[],trend:[]};const mean=valid.reduce((sum,d)=>sum+Number(d.rv),0)/valid.length,x0=Number(valid[0].t),xs=valid.map(d=>(Number(d.t)-x0)/86400),ys=valid.map(d=>Number(d.rv));let trend=[];if(valid.length>1){const xMean=xs.reduce((sum,x)=>sum+x,0)/xs.length,yMean=mean,den=xs.reduce((sum,x)=>sum+(x-xMean)**2,0),slope=den?xs.reduce((sum,x,i)=>sum+(x-xMean)*(ys[i]-yMean),0)/den:0;trend=xs.map(x=>yMean+slope*(x-xMean));}return {mean,x:valid.map(d=>iso(d.t)),average:valid.map(()=>mean),trend};}
function candleIntervalLabel(){return ({'1s':'1 с','1m':'1 мин','5m':'5 мин','15m':'15 мин','30m':'30 мин','1h':'1 ч','4h':'4 ч','1d':'1 д'})[state.interval]||state.interval;}
function extrema(values,lowValue=x=>x,highValue=lowValue){let low=Infinity,high=-Infinity;for(const item of values){low=Math.min(low,lowValue(item));high=Math.max(high,highValue(item));}return [low,high];}
function updateCandleReadout(bars,index){const box=$('candleReadout'),title=$('candleTitle'),values=$('candleValues');if(!box||!title||!values)return;const candle=bars[index];if(!candle){box.classList.add('hidden');return;}box.classList.remove('hidden');const profile=state.profile||{},venue=profile.venue==='bybit'?'Bybit':'Binance';const seconds=Number(candle.seconds)||Number(chartView()?.display_seconds)||({'1s':1,'1m':60,'5m':300,'15m':900,'30m':1800,'1h':3600,'4h':14400,'1d':86400})[state.interval];title.textContent=`${profile.symbol||''} · ${displayPeriod(seconds)} · ${venue}`;const delta=candleDelta(candle,bars[index-1]),sign=delta?(delta.absolute>0?'+':''):'';const change=delta?`${sign}${priceNum(delta.absolute)} (${sign}${num(delta.percent,2)}%)`:'—';const changeClass=delta?(delta.absolute>=0?'positive':'negative'):'';const hasVolume=candle.volume!==null&&candle.volume!==undefined&&Number.isFinite(Number(candle.volume));values.innerHTML=`<span class="candle-time">${esc(utc(candle.t))} UTC</span><span><b>O</b> ${priceNum(candle.open)}</span><span><b>H</b> ${priceNum(candle.high)}</span><span><b>L</b> ${priceNum(candle.low)}</span><span><b>C</b> ${priceNum(candle.close)}</span><span><b>V</b> ${hasVolume?num(candle.volume,8)+' '+esc(profile.base_asset||''):'—'}</span><span class="${changeClass}">${change}</span>`;}
let toastTimer;
function toast(message){$('toast').textContent=message;$('toast').classList.remove('hidden');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').classList.add('hidden'),5500);}
function error(message){$('alert').textContent=message;$('alert').classList.toggle('hidden',!message);}
async function api(path,body){const r=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});const data=await r.json();if(!r.ok)throw Error(data.error||`HTTP ${r.status}`);return data;}
function params(windowRange=null){const query=new URLSearchParams({strategy:state.profile.id,start:$('start').value,end:$('end').value,interval:state.interval,fee:$('fee').value||'0.1'});if(windowRange){query.set('window_start',String(windowRange.start));query.set('window_end',String(windowRange.end));}return query;}
function getBaseForm(){const maxGrids=state.profile?.venue==='bybit'?200:500;const lower=Number($('lower').value),upper=Number($('upper').value),n=Number($('grids').value),investment=Number($('investment').value);if(!Number.isFinite(lower+upper+investment)||lower<=0||upper<=lower||!Number.isInteger(n)||n<2||n>maxGrids||investment<=0)throw Error('Задайте положительный диапазон, капитал и от 2 до '+maxGrids+' интервалов.');return {strategy:state.profile.id,venue:state.profile.venue,symbol:state.profile.symbol,lower,upper,intervals:n,investment,mode:$('mode').value,fee_pct:Number($('fee').value),trailing_up:$('trailing').checked,trigger_price:$('triggerEnabled').checked?$('triggerPrice').value:null,take_profit:$('tpsl').checked?$('takeProfit').value:null,stop_loss:$('tpsl').checked?$('stopLoss').value:null,sell_all_on_stop:$('sellOnStop').checked};}
function referenceForm(){const p=state.profile;$('lower').value=p.lower;$('upper').value=p.upper;$('grids').value=p.intervals;$('investment').value=p.investment;$('mode').value=p.mode||'unknown';$('fee').value=p.fee_pct;$('trailing').checked=p.trailing_up===true;$('triggerEnabled').checked=!!p.trigger_price;$('triggerPrice').value=p.trigger_price||'';$('tpsl').checked=!!(p.take_profit||p.stop_loss);$('takeProfit').value=p.take_profit||'';$('stopLoss').value=p.stop_loss||'';$('sellOnStop').checked=p.sell_all_on_stop===true;$('feeStatus').textContent=p.fee_status;$('referenceQuantity').textContent=p.quantity_per_order_csv?num(p.quantity_per_order_csv,8)+' '+p.base_asset:'Не установлено';$('formError').textContent='';state.preview=false;toggleConditions();formHints();}
function formHints(){try{const f=getForm();$('levelsCount').textContent=f.intervals+1;$('stepValue').textContent=f.mode==='arithmetic'?priceNum((f.upper-f.lower)/f.intervals)+' '+quoteAsset():f.mode==='geometric'?num(((f.upper/f.lower)**(1/f.intervals)-1)*100,3)+' %':'Выберите режим';}catch{$('levelsCount').textContent='—';$('stepValue').textContent='—';}}
function toggleConditions(){$('triggerPrice').classList.toggle('hidden',!$('triggerEnabled').checked);$('tpSlFields').classList.toggle('hidden',!$('tpsl').checked);}
function setProfile(id){state.mode='history';state.computed=null;state.resultId=null;state.profile=state.profiles.find(p=>p.id===id)||state.profiles[0];const p=state.profile;$('strategy').value=p.id;document.body.classList.toggle('bybit',p.venue==='bybit');document.querySelectorAll('[data-exchange]').forEach(b=>b.classList.toggle('active',b.dataset.exchange===p.venue));$('strategyCaption').textContent=p.custom?'Исследование спотовой пары':'Стратегия '+p.id;$('coin').textContent=p.base_asset==='BTC'?'₿':p.base_asset==='ETH'?'Ξ':p.base_asset.slice(0,3);$('coin').style.fontSize=['BTC','ETH'].includes(p.base_asset)?'22px':'13px';referenceForm();metrics();referenceDetails();state.page=0;state.vol=null;if(typeof researchProfileChanged==='function')researchProfileChanged();if(typeof zoneProfileChanged==='function')zoneProfileChanged();loadView();}
function metrics(){if(typeof zoneMetricsActive==='function'&&zoneMetricsActive())return zoneRenderSummary();if(state.mode==='simulation'&&state.computed)return renderSimMetrics();const p=state.profile;
$('metricsTitle').textContent='Показатели бота';
const values=[['Инвестиции',p.investment,p.quote_asset,false],['Общий PnL',p.total_profit,p.quote_asset,true],['Прибыль сетки',p.grid_profit,p.quote_asset,true],['Плавающий PnL',p.floating_profit,p.quote_asset,true],['Капитал на снимке',p.approximate_equity,p.quote_asset,false]];
$('metrics').innerHTML=values.map(([label,v,unit,col])=>`<div><div class="metric-label">${label}</div><div class="metric-value ${col&&v!==null?(Number(v)>=0?'positive':'negative'):''}">${v!==null?money(v):'—'}</div><div class="metric-sub">${v!==null?unit:'Нет данных'}</div></div>`).join('');
$('snapshotLabel').textContent='Снимок: '+p.snapshot_date+' · не текущая котировка';}
function referenceDetails(){const p=state.profile;const pairs=[['Режим',p.mode==='arithmetic'?'Арифметический':p.mode==='geometric'?'Геометрический':'Не подтверждён скриншотом'],['Ценовой диапазон',priceNum(p.lower)+' – '+priceNum(p.upper)+' '+p.quote_asset],['Количество сеток',p.intervals],['Начальные инвестиции',money(p.investment)+' '+p.quote_asset],['Начальная цена',p.initial_price?priceNum(p.initial_price)+' '+p.quote_asset:'Нет данных'],['Начальная покупка',p.initial_buy?num(p.initial_buy,8)+' '+p.base_asset:'Нет данных'],['Резерв на скриншоте',p.reserve_quote?money(p.reserve_quote)+' '+p.quote_asset+' + '+num(p.reserve_base,8):'Нет данных'],['Трейлинг-ап',p.trailing_up===null?'Не установлен':p.trailing_up?'Включён':'Выключен'],['Запуск',p.created_local],[p.custom?'Пара':'Номер стратегии',p.custom?pairLabel(p):p.id],['Комиссия',p.fee_status],['Продать базовый актив на стопе',p.sell_all_on_stop===null?'Не установлено':p.sell_all_on_stop?'Да':'Нет']];$('referenceDetails').innerHTML=pairs.map(([a,b])=>`<dl><dt>${esc(a)}</dt><dd>${esc(b)}</dd></dl>`).join('');$('identityNote').textContent=p.identity+'. Геометрия и условные переходы проверяются отдельно от рыночного исполнения и учёта активов.';}
async function loadView(windowRange=null){
if(state.chartDetailTimer!==null){clearTimeout(state.chartDetailTimer);state.chartDetailTimer=null;}
if(windowRange)state.chartRange=[iso(windowRange.start),iso(windowRange.end)];else{state.chartRange=null;state.chartYRange=null;}
const selectedSeconds=({'1s':1,'1m':60,'5m':300,'15m':900,'30m':1800,'1h':3600,'4h':14400,'1d':86400})[state.interval];
const displayedSeconds=Number(chartView()?.display_seconds);
if(state.mode==='simulation'&&state.computed&&selectedSeconds<Number(state.computed.base_seconds)){
  if(typeof studyViewSequence==='number')studyViewSequence++;
  state.mode='history';state.computed=null;state.resultId=null;state.calculation=null;
  setModeButtons();metrics();
}
if(state.mode==='simulation'&&state.resultId)return loadComputed(state.resultId,false,windowRange);
if(displayedSeconds&&displayedSeconds!==selectedSeconds){
  if(!window.LightweightCharts)Plotly.purge('priceChart');$('candleReadout')?.classList.add('hidden');
}
const seq=++state.viewSeq;error('');$('chartLoading').classList.remove('hidden');
try{const data=await api('/api/view?'+params(windowRange));if(seq!==state.viewSeq||state.mode!=='history')return;
state.view=data;state.page=0;state.vol=null;const last=data.candles.at(-1);
$('marketPrice').textContent=last?priceNum(last.close):'—';$('priceDate').textContent=last?utc(last.t+last.seconds)+' UTC':'Котировки не загружены';
$('quoteSource').textContent=data.source;$('equityNote').textContent=data.equity_note;
$('coverageNote').textContent=data.empty||`${data.candles.length.toLocaleString('ru-RU')} свечей · ${data.aggregated?'Обзор '+displayPeriod(data.display_seconds)+', выбран интервал '+displayPeriod(data.requested_seconds)+'. При увеличении до диапазона не более 7 000 свечей загрузятся точные свечи выбранного интервала.':'Исходный период '+displayPeriod(data.display_seconds)+'.'}`;
const has1s=data.catalog.some(c=>c.venue===state.profile.venue&&c.symbol===state.profile.symbol&&c.seconds===1);
document.querySelector('[data-tf="1s"]').disabled=!has1s;document.querySelector('[data-tf="1s"]').title=has1s?'Секундные свечи':'Сначала импортируйте исходные свечи 1 секунда';
drawPrice();renderOrders();renderCatalog(data.catalog);if(typeof seedPairPrices==='function')seedPairPrices(data.first_price);
$('appStatus').textContent='Данные готовы · '+state.profile.venue.toUpperCase();if(state.tab==='volatility'&&!windowRange)loadVol();
}catch(e){if(seq===state.viewSeq)error(e.message);}finally{if(seq===state.viewSeq)$('chartLoading').classList.add('hidden');}}
function gridLevels(){if(state.mode==='simulation'&&state.computed)return state.computed.levels;let f;try{f=state.preview?getForm():{lower:Number(state.profile.lower),upper:Number(state.profile.upper),intervals:state.profile.intervals,mode:state.profile.mode};}catch{return [];}if(!f.mode||f.mode==='unknown')return [];return Array.from({length:f.intervals+1},(_,i)=>{const v=f.mode==='arithmetic'?f.lower+i*(f.upper-f.lower)/f.intervals:f.lower*(f.upper/f.lower)**(i/f.intervals);return Math.floor((v+1e-8)*100)/100;});}
function baseLayout(){return {paper_bgcolor:css('--chart'),plot_bgcolor:css('--chart'),font:{family:'Segoe UI, Arial',size:10,color:css('--muted')},margin:{l:14,r:78,t:15,b:34},showlegend:false,hovermode:'x unified',dragmode:'pan'};}
const plotConfig={responsive:true,displaylogo:false,scrollZoom:true,displayModeBar:false};
const pricePlotConfig={...plotConfig,scrollZoom:false};
function displayPeriod(seconds){return ({1:'1 с',60:'1 мин',300:'5 мин',900:'15 мин',1800:'30 мин',3600:'1 ч',14400:'4 ч',86400:'1 д'})[seconds]||`${seconds} с`;}
function plotTimestamp(value){
if(typeof value==='number')return value>1e11?value/1000:value;
const input=String(value).replace(' ','T');
return Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(input)?input:input+'Z')/1000;
}
function chartBounds(view){
const bars=view?.candles||[];
const start=Number(view?.start??view?.window_start??bars[0]?.t);
const end=Number(view?.end??view?.window_end??(bars.at(-1)?.t+bars.at(-1)?.seconds));
if(!Number.isFinite(start)||!Number.isFinite(end)||end<=start)return null;
return {start,end:end+(end-start)*.05};
}
function chartDefaultRange(view){
const bounds=chartBounds(view);
return bounds?[iso(bounds.start),iso(bounds.end)]:[iso(Date.parse($('start').value+'T00:00:00Z')/1000),iso(Date.parse($('end').value+'T00:00:00Z')/1000)];
}
function clampChartRange(range,view){
const bounds=chartBounds(view);if(!bounds)return range;
let start=plotTimestamp(range[0]),end=plotTimestamp(range[1]);
if(!Number.isFinite(start)||!Number.isFinite(end)||end<=start)return chartDefaultRange(view);
const width=Math.min(end-start,bounds.end-bounds.start);
if(start<bounds.start){start=bounds.start;end=start+width;}
if(end>bounds.end){end=bounds.end;start=end-width;}
return [iso(start),iso(end)];
}
function rangesEqual(a,b){return !!a&&!!b&&Math.abs(plotTimestamp(a[0])-plotTimestamp(b[0]))<.5&&Math.abs(plotTimestamp(a[1])-plotTimestamp(b[1]))<.5;}
function chartDetailWindow(range,view){
if(!range||!view)return null;
const requested=Number(view.requested_seconds),start=Number(view.start??view.window_start),end=Number(view.end??view.window_end);
if(!Number.isFinite(requested)||requested<=0||!Number.isFinite(start)||!Number.isFinite(end)||end<=start)return null;
const selectedSeconds=({'1s':1,'1m':60,'5m':300,'15m':900,'30m':1800,'1h':3600,'4h':14400,'1d':86400})[state.interval];
if(requested!==selectedSeconds)return null;
const left=Math.max(start,Math.floor(plotTimestamp(range[0]))),right=Math.min(end,Math.ceil(plotTimestamp(range[1])));
if(right<=left||Math.ceil((right-left)/requested)>7000)return null;
const loadedStart=Number(view.window_start??view.start),loadedEnd=Number(view.window_end??view.end);
const loadedContains=left>=loadedStart&&right<=loadedEnd;
if(!view.aggregated&&loadedContains)return null;
return {start:left,end:right};
}
function scheduleChartDetail(range,view){
if(state.chartDetailTimer!==null){clearTimeout(state.chartDetailTimer);state.chartDetailTimer=null;}
const windowRange=chartDetailWindow(range,view);if(!windowRange)return;
state.chartDetailTimer=setTimeout(()=>{
state.chartDetailTimer=null;
if(state.mode==='simulation'&&state.resultId&&typeof loadComputed==='function')loadComputed(state.resultId,false,windowRange);
else if(state.mode==='history')loadView(windowRange);
},180);
}
function syncPlotRange(node,range){
if(node?._fullLayout&&!rangesEqual(range,node._fullLayout.xaxis?.range)){
  Plotly.relayout(node,{'xaxis.range':range,'meta.spotgridRangeSync':true});
}
}
function chartRangeChanged(event){
if(event['meta.spotgridRangeSync']===true)return;
if(event['yaxis.autorange']===true)state.chartYRange=null;
const y0=event['yaxis.range[0]']??event['yaxis.range']?.[0],y1=event['yaxis.range[1]']??event['yaxis.range']?.[1];
if(y0!==undefined&&y1!==undefined&&Number.isFinite(Number(y0))&&Number.isFinite(Number(y1)))state.chartYRange=[Number(y0),Number(y1)];
let from=event['xaxis.range[0]']??event['xaxis.range']?.[0],to=event['xaxis.range[1]']??event['xaxis.range']?.[1];
if(event['xaxis.autorange']===true){state.chartRange=null;from=to=null;}
if(from===undefined||to===undefined){if(from!==null||to!==null)return;}
const view=chartView();if(!view)return;
const next=from===null?chartDefaultRange(view):clampChartRange([from,to],view);
if(!rangesEqual(next,state.chartRange))state.chartRange=next;
if(window.LightweightCharts)syncTradingPriceRange(next);
const price=$('priceChart'),peers=['equityChart','drawdownChart'].map($).filter(node=>node&&node._fullLayout);
const current=price?._fullLayout?.xaxis?.range;
if(current)syncPlotRange(price,next);
for(const node of peers)syncPlotRange(node,next);
scheduleChartDetail(next,view);
}
function bindPriceWheelZoom(node){
if(node._spotGridWheelHandler)node.removeEventListener('wheel',node._spotGridWheelHandler);
const handler=event=>{
const full=node._fullLayout,size=full?._size,axis=full?.xaxis,yaxis=full?.yaxis,view=chartView();
if(!size||!axis||!yaxis||!view)return;
const rect=node.getBoundingClientRect(),x=event.clientX-rect.left,y=event.clientY-rect.top;
if(y<size.t||y>size.t+size.h)return;
const scaleX=size.l+size.w,overPriceScale=x>=scaleX;
if(!overPriceScale&&(x<size.l||x>scaleX))return;
event.preventDefault();event.stopPropagation();
const factor=event.deltaY<0?.8:1.25;
if(overPriceScale){
const range=state.chartYRange||yaxis.range?.map(Number);if(!range||range.length!==2)return;
const fraction=Math.max(0,Math.min(1,(y-size.t)/size.h)),center=range[1]-(range[1]-range[0])*fraction;
let next=range.map(value=>center+(value-center)*factor);
const minSpan=Math.max(Math.abs(center)*1e-9,10**(-priceDigits(chartView()?.candles?.at(-1)?.close||center))*2);
if(next[1]-next[0]<minSpan)next=[center-minSpan/2,center+minSpan/2];
state.chartYRange=next;Plotly.relayout(node,{'yaxis.range':next});
return;
}
const range=state.chartRange||chartDefaultRange(view),start=plotTimestamp(range[0]),end=plotTimestamp(range[1]);
const fraction=Math.max(0,Math.min(1,(x-size.l)/size.w)),center=start+(end-start)*fraction;
const next=clampChartRange([iso(center+(start-center)*factor),iso(center+(end-center)*factor)],view);
state.chartRange=next;Plotly.relayout(node,{'xaxis.range':next});
};
node._spotGridWheelHandler=handler;node.addEventListener('wheel',handler,{passive:false});
}
function resetChartView(){state.chartRange=null;state.chartYRange=null;if(chartView())drawPrice();}
function chartView(){return state.mode==='simulation'&&state.computed?state.computed:state.view;}
const paneNames={equity:'эквити и баланса',drawdown:'просадки'};
function setPaneCollapsed(name,collapsed){const pane=$(name+'Pane'),button=$('toggle'+name[0].toUpperCase()+name.slice(1));pane.classList.toggle('collapsed',collapsed);button.setAttribute('aria-expanded',String(!collapsed));button.setAttribute('aria-label',(collapsed?'Развернуть':'Свернуть')+' график '+paneNames[name]);button.title=button.getAttribute('aria-label');button.textContent=collapsed?'⌃':'⌄';localStorage.setItem('spotgrid-pane-'+name,collapsed?'closed':'open');if(chartView()&&(window.LightweightCharts||!collapsed))drawPrice();}
function sampledEquityPoints(points,seconds){
  if(points.length<=6000)return points;
  const keep=new Set([0,points.length-1]),bucket=Math.ceil(points.length/1500);
  for(let i=1;i<points.length;i++)if(points[i].t-points[i-1].t>seconds*1.5){keep.add(i-1);keep.add(i);}
  for(let start=0;start<points.length;start+=bucket){
    const end=Math.min(points.length,start+bucket);
    for(const key of ['value','cash','drawdown']){
      let min=Infinity,max=-Infinity,minIndex=start,maxIndex=start;
      for(let i=start;i<end;i++){const value=Number(points[i][key]);if(value<min){min=value;minIndex=i;}if(value>max){max=value;maxIndex=i;}}
      keep.add(minIndex);keep.add(maxIndex);
    }
  }
  return [...keep].sort((a,b)=>a-b).map(i=>points[i]);
}
function equitySeries(points,seconds){const xs=[],value=[],cash=[],drawdown=[],gapTimes=new Set();for(let i=1;i<points.length;i++)if(points[i].t-points[i-1].t>seconds*1.5)gapTimes.add(points[i].t);for(const point of sampledEquityPoints(points,seconds)){if(gapTimes.has(point.t)){xs.push(iso(point.t-1));value.push(null);cash.push(null);drawdown.push(null);}xs.push(iso(point.t));value.push(Number(point.value));cash.push(Number(point.cash));drawdown.push(Number(point.drawdown));}return {xs,value,cash,drawdown};}
function drawIndicator(id,traces,series,view,percent,emptyText){const node=$(id);if(node.parentElement.classList.contains('collapsed'))return;const layout=baseLayout();layout.margin={l:14,r:78,t:4,b:32};layout.xaxis={type:'date',range:state.chartRange||chartDefaultRange(view),gridcolor:css('--line'),zeroline:false,showspikes:true,spikecolor:css('--muted'),spikedash:'dot',tickformat:'%d %b\n%H:%M',rangeslider:{visible:false}};layout.yaxis={side:'right',gridcolor:css('--line'),zeroline:true,zerolinecolor:css('--line'),tickformat:percent?'.1f':'.'+quoteDigits()+'f',ticksuffix:percent?'%':''};if(series.length){const [low,high]=extrema(series),pad=Math.max((high-low)*.15,Math.abs(high)*.0005,percent?.1:10**(-quoteDigits()));layout.yaxis.range=percent?[Math.min(low-pad,-.1),Math.max(0,high+pad)]:[low-pad,high+pad];}else{layout.xaxis.showticklabels=false;layout.yaxis.visible=false;layout.annotations=[{text:emptyText,xref:'paper',yref:'paper',x:.5,y:.5,showarrow:false,font:{size:10,color:css('--muted')}}];}Plotly.react(id,traces,layout,plotConfig).then(()=>{node.removeAllListeners?.('plotly_relayout');node.on('plotly_relayout',chartRangeChanged);});}
function drawPrice(){if(!chartView())return;const v=chartView(),bars=v.candles;if(window.LightweightCharts){renderPriceLightweight(v,bars);return;}const e=equitySeries(v.equity||[],Number(v.display_seconds)||({ '1s':1,'1m':60,'5m':300,'15m':900,'30m':1800,'1h':3600,'4h':14400,'1d':86400}[state.interval]));{const traces=[];if(bars.length)traces.push({type:'candlestick',x:bars.map(b=>iso(b.t)),open:bars.map(b=>b.open),high:bars.map(b=>b.high),low:bars.map(b=>b.low),close:bars.map(b=>b.close),increasing:{line:{color:css('--green'),width:1},fillcolor:css('--green')},decreasing:{line:{color:css('--red'),width:1},fillcolor:css('--red')},hoverinfo:'none',name:'Цена',yaxis:'y',xaxis:'x'});
const zoneContext=typeof zoneIsActive==='function'&&zoneIsActive();
if($('showTrades').checked&&!zoneContext)for(const side of ['BUY','SELL']){const rows=v.orders.filter(o=>o.side===side&&Number(o.quantity)>0);traces.push({type:'scatter',mode:'markers',x:rows.map(r=>iso(r.t)),y:rows.map(r=>Number(r.price)),marker:{symbol:side==='BUY'?'triangle-up':'triangle-down',size:8,color:side==='BUY'?css('--green'):css('--red'),line:{width:1,color:css('--chart')}},customdata:rows.map(r=>[r.id,r.quantity,r.simulated?'OHLC, этап '+r.phase:'CSV, строка '+r.source_line]),hovertemplate:`${side==='BUY'?'Покупка':'Продажа'} %{y:.${priceDigits(bars.at(-1)?.close)}f}<br>%{x}<br>Количество %{customdata[1]}<br>Ордер %{customdata[0]}<br>Источник %{customdata[2]}<extra></extra>`,name:side,yaxis:'y',xaxis:'x'});}if(typeof zonePriceTraces==='function')zonePriceTraces(traces);
const layout=baseLayout();layout.xaxis={type:'date',range:state.chartRange||chartDefaultRange(v),gridcolor:css('--line'),zeroline:false,showspikes:true,spikecolor:css('--muted'),spikedash:'dot',tickformat:'%d %b\n%H:%M',rangeslider:{visible:false}};layout.yaxis={side:'right',gridcolor:css('--line'),zeroline:false,tickformat:'.'+priceDigits(bars.at(-1)?.close)+'f'};layout.annotations=[];layout.shapes=[];
if($('showGrid').checked){const zoneGrid=zoneContext&&typeof zoneGridShapes==='function'&&zoneGridShapes(layout);if(!zoneGrid){const last=bars.at(-1)?.close||Number(state.profile.initial_price||state.profile.current_price_snapshot);for(const level of gridLevels())layout.shapes.push({type:'line',xref:'paper',x0:0,x1:1,yref:'y',y0:level,y1:level,line:{color:level<=last?'rgba(14,203,129,.38)':'rgba(246,70,93,.38)',width:.7,dash:'dash'},layer:'below'});}}
if(typeof zoneDecoratePrice==='function')zoneDecoratePrice(layout);
if(!bars.length)layout.annotations.push({text:'Нет свечей за выбранный период<br>Импортируйте котировки во вкладке «Котировки и импорт»',xref:'paper',yref:'paper',x:.5,y:.65,showarrow:false,font:{size:12,color:css('--muted')},bgcolor:css('--chart'),borderpad:12});
if(bars.length){const [low,high]=extrema(bars,b=>b.low,b=>b.high),pad=Math.max((high-low)*.08,high*.001);layout.yaxis.range=state.chartYRange||[low-pad,high+pad];}
Plotly.react('priceChart',traces,layout,pricePlotConfig).then(()=>{const node=$('priceChart');node.removeAllListeners?.('plotly_relayout');node.removeAllListeners?.('plotly_hover');node.removeAllListeners?.('plotly_unhover');node.on('plotly_relayout',chartRangeChanged);node.on('plotly_hover',event=>{const point=event?.points?.find(p=>p.curveNumber===0);const index=point?.pointNumber??point?.pointIndex;if(Number.isInteger(index))updateCandleReadout(bars,index);});node.on('plotly_unhover',()=>updateCandleReadout(bars,bars.length-1));updateCandleReadout(bars,bars.length-1);bindPriceWheelZoom(node);if(typeof zoneOnPricePlot==='function')zoneOnPricePlot(node);});}
const noEquity=state.profile.custom?'Новая пара: задайте параметры и нажмите «Рассчитать»':state.profile.venue==='bybit'?'Для эквити нужна история исполнений Bybit':'Для эквити нужны котировки после запуска бота';
const equityTraces=e.xs.length?[{type:'scatter',mode:'lines',x:e.xs,y:e.value,line:{color:css('--accent'),width:1.7},fill:'tozeroy',fillcolor:state.profile.venue==='bybit'?'rgba(247,166,0,.09)':'rgba(240,185,11,.09)',connectgaps:false,name:'Эквити',hovertemplate:'Эквити %{y:.'+quoteDigits()+'f} '+quoteAsset()+'<extra></extra>'},{type:'scatter',mode:'lines',x:e.xs,y:e.cash,line:{color:'#55b8d5',width:1.5},connectgaps:false,name:'Баланс',hovertemplate:'Баланс %{y:.'+quoteDigits()+'f} '+quoteAsset()+'<extra></extra>'}]:[];
drawIndicator('equityChart',equityTraces,[...e.value,...e.cash].filter(Number.isFinite),v,false,noEquity);
const drawdownTraces=e.xs.length?[{type:'scatter',mode:'lines',x:e.xs,y:e.drawdown,line:{color:'#ec6b72',width:1.5},fill:'tozeroy',fillcolor:'rgba(236,107,114,.17)',connectgaps:false,name:'Просадка',hovertemplate:'Просадка %{y:.2f}%<extra></extra>'}]:[];
drawIndicator('drawdownChart',drawdownTraces,e.drawdown.filter(Number.isFinite),v,true,noEquity);}
function renderOrders(){const filter=$('sideFilter').value;const rows=(chartView()?.orders||[]).filter(r=>filter==='all'||r.side===filter).slice().reverse();const size=25;state.page=Math.min(state.page,Math.max(0,Math.ceil(rows.length/size)-1));const page=rows.slice(state.page*size,(state.page+1)*size);$('ordersBody').innerHTML=page.map(r=>`<tr title="${r.simulated?'Симуляция · этап '+r.phase:'Ордер '+esc(r.id)+' · строка CSV '+r.source_line}"><td>${utc(r.t)}</td><td><span class="side-badge ${r.side==='SELL'?'sell':''}">${r.side==='BUY'?'Покупка':'Продажа'}</span></td><td>${esc(r.type)}</td><td>${Number(r.quantity)>0?priceNum(r.price):'—'}</td><td>${num(r.quantity,8)}</td><td>${priceNum(r.limit_price)}</td><td>${esc(r.status)}</td></tr>`).join('')||'<tr><td class="empty-cell" colspan="7">Нет записей этой стратегии в выбранном диапазоне. Для Bybit история исполнений ещё не предоставлена.</td></tr>';$('orderCount').textContent=rows.length;$('tableInfo').textContent=rows.length?`${state.page*size+1}–${Math.min((state.page+1)*size,rows.length)} из ${rows.length} · времена событий из CSV, приведённые к UTC`:'Нет строк';$('prevPage').disabled=state.page===0;$('nextPage').disabled=(state.page+1)*size>=rows.length;}
function renderCatalog(rows){$('catalogBody').innerHTML=rows.map(r=>`<tr><td>${esc(r.venue)}</td><td>${esc(r.symbol)}</td><td>${r.seconds} с</td><td>${utc(r.start)}</td><td>${utc(r.end)}</td><td>${num(r.rows,0)}</td></tr>`).join('')||'<tr><td colspan="6" class="empty-cell">Локальная история ещё не загружена.</td></tr>';}
function tab(name){state.tab=name;document.querySelectorAll('[data-tab]').forEach(b=>{const yes=b.dataset.tab===name;b.classList.toggle('active',yes);b.setAttribute('aria-selected',yes);});document.querySelectorAll('.tab-content').forEach(el=>el.classList.toggle('hidden',el.id!=='tab-'+name));document.querySelectorAll('[data-nav]').forEach(b=>b.classList.toggle('selected',b.dataset.nav===(['volatility','data','compute'].includes(name)?name:'workspace')));if(name==='volatility'){if(state.vol)drawVol();else loadVol();}if(name==='management'&&typeof loadManagement==='function')loadManagement();if(name==='compute'&&typeof loadCompute==='function')loadCompute();}
async function loadVol(){const seq=++state.volSeq;const profile=state.profile.id;const query=params();query.set('timezone',$('volTimezone').value);$('volWarnings').textContent='Считается минутная волатильность…';try{const data=await api('/api/volatility?'+query);if(seq!==state.volSeq||profile!==state.profile.id)return;state.vol=data;drawVol();}catch(e){$('volWarnings').textContent=e.message;}}
function smallLayout(){return {...baseLayout(),margin:{l:46,r:15,t:15,b:42},xaxis:{gridcolor:css('--line'),zeroline:false},yaxis:{gridcolor:css('--line'),zeroline:false,rangemode:'tozero',ticksuffix:' %'}};}
function drawVol(){const v=state.vol;if(!v)return;$('volFacts').innerHTML=[['Полных дней',num(v.complete_days,0)],['Минутных доходностей',num(v.valid_returns,0)],['Разрывов',num(v.gap_count,0)],['Представленные годы',v.years.join(', ')||'—']].map(([k,n])=>`<div><span>${k}</span><strong>${n}</strong></div>`).join('');$('volWarnings').textContent=v.coverage_warnings.join(' ')||v.inference;
const days=v.days,guides=volatilityGuides(days),traces=[{type:'scatter',mode:'lines+markers',x:days.map(d=>iso(d.t)),y:days.map(d=>d.complete?d.rv:null),line:{color:css('--accent'),width:1.5},marker:{size:4},customdata:days.map(d=>[d.regime,d.count]),hovertemplate:'Дневная RV %{y:.3f}%<br>%{x}<br>%{customdata[0]} · %{customdata[1]} минут<extra></extra>',connectgaps:false,name:'Дневная RV'}];if(guides.mean!==null)traces.push({type:'scatter',mode:'lines',x:guides.x,y:guides.average,line:{color:'#55b8d5',width:1.5,dash:'dot'},name:'Средняя RV',hovertemplate:'Средняя RV %{y:.3f}%<extra></extra>'});if(guides.trend.length)traces.push({type:'scatter',mode:'lines',x:guides.x,y:guides.trend,line:{color:'#ec6b72',width:1.7,dash:'dash'},name:'Линейный тренд',hovertemplate:'Тренд RV %{y:.3f}%<extra></extra>'});const layout={...smallLayout(),showlegend:true,legend:{orientation:'h',x:0,y:1.14,xanchor:'left',yanchor:'bottom'},margin:{...smallLayout().margin,t:38},yaxis:{...smallLayout().yaxis,title:{text:'Дневная RV'}},annotations:days.length?[]:[{text:'Нужны минутные котировки',x:.5,y:.5,xref:'paper',yref:'paper',showarrow:false}]};Plotly.react('volSeries',traces,layout,plotConfig);
const z=Array.from({length:7},()=>Array(24).fill(null)),counts=Array.from({length:7},()=>Array(24).fill(0));for(const c of v.heatmap){z[c.day][c.hour]=c.rv;counts[c.day][c.hour]=c.n;}
Plotly.react('volHeatmap',[{type:'heatmap',x:Array.from({length:24},(_,i)=>i),y:['Пн','Вт','Ср','Чт','Пт','Сб','Вс'],z,customdata:counts,colorscale:[[0,'#25343c'],[.5,'#3d8c81'],[1,'#f0b90b']],hoverongaps:false,colorbar:{thickness:8,ticksuffix:'%',len:.8},hovertemplate:'%{y}, %{x}:00<br>RV %{z:.3f}%<br>Полных часов: %{customdata}<extra></extra>'}],{...smallLayout(),margin:{l:30,r:40,t:5,b:30},xaxis:{dtick:4},yaxis:{autorange:'reversed'}},plotConfig);drawSeason();}
function drawSeason(){if(!state.vol)return;const key=$('seasonGroup').value,rows=state.vol[key];const labels={by_weekday:['Пн','Вт','Ср','Чт','Пт','Сб','Вс'],by_month:['','Янв','Фев','Мар','Апр','Май','Июн','Июл','Авг','Сен','Окт','Ноя','Дек'],by_season:['Зима','Весна','Лето','Осень']};Plotly.react('seasonChart',[{type:'bar',x:rows.map(r=>key==='by_hour'?`${r.key}:00`:labels[key][r.key]),y:rows.map(r=>r.mean),customdata:rows.map(r=>[r.n,r.median]),marker:{color:css('--accent')},hovertemplate:'%{x}<br>Средняя RV %{y:.3f}%<br>Медиана %{customdata[1]:.3f}%<br>Наблюдений %{customdata[0]}<extra></extra>'}],{...smallLayout(),yaxis:{...smallLayout().yaxis,title:{text:key==='by_hour'?'Часовая RV':'Дневная RV'}}},plotConfig);}
async function download(){try{error('');const p=state.profile;await api('/api/download',{venue:p.venue,symbol:p.symbol,start:$('start').value,end:$('end').value});$('download').disabled=true;$('jobStatus').classList.remove('hidden');pollJobs();}catch(e){error(e.message);}}
async function refreshHistory(){try{error('');const p=state.profile;const job=await api('/api/refresh-history',{venue:p.venue,symbol:p.symbol});if(job.older_gap_outside_window)toast('Есть пропуск старше года: обновите его отдельным историческим интервалом.');$('download').disabled=true;$('refreshHistory').disabled=true;$('jobStatus').classList.remove('hidden');pollJobs();}catch(e){error(e.message);}}
let pollTimer;
async function pollJobs(){clearTimeout(pollTimer);try{const jobs=await api('/api/jobs');const job=jobs.at(-1);if(!job)return;$('jobStatus').classList.remove('hidden');$('jobStatus').textContent=job.message+(job.result?.warnings?.length?' · '+job.result.warnings.slice(0,3).join('; '):'');$('download').disabled=job.status==='running';$('refreshHistory').disabled=job.status==='running';if(job.status==='running')pollTimer=setTimeout(pollJobs,1500);else if(job.status==='done'||job.status==='partial'){toast(job.message);loadView();}}catch(e){$('download').disabled=false;$('refreshHistory').disabled=false;error(e.message);}}
function bind(){document.querySelectorAll('[data-exchange]').forEach(b=>b.onclick=()=>{const options=state.profiles.filter(p=>p.venue===b.dataset.exchange);$('strategy').innerHTML=options.map(p=>`<option value="${p.id}">${esc(pairLabel(p))}</option>`).join('');setProfile(options[0].id);});$('strategy').onchange=()=>setProfile($('strategy').value);document.querySelectorAll('[data-tf]').forEach(b=>b.onclick=()=>{state.interval=b.dataset.tf;document.querySelectorAll('[data-tf]').forEach(x=>x.classList.toggle('active',x===b));loadView();});document.querySelectorAll('[data-days]').forEach(b=>b.onclick=()=>{const cats=(state.view?.catalog||[]).filter(c=>c.venue===state.profile.venue&&c.symbol===state.profile.symbol);const end=cats.length?Math.max(...cats.map(c=>c.end)):new Date($('end').value).getTime()/1000;const start=b.dataset.days==='all'?(cats.length?Math.min(...cats.map(c=>c.start)):end-30*86400):end-Number(b.dataset.days)*86400;$('start').value=iso(start).slice(0,10);$('end').value=iso(end).slice(0,10);document.querySelectorAll('[data-days]').forEach(x=>x.classList.toggle('active',x===b));if(typeof markResearchStale==='function')markResearchStale();loadView();});$('showGrid').onchange=drawPrice;$('showTrades').onchange=drawPrice;$('resetChart').onclick=resetChartView;document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>tab(b.dataset.tab));document.querySelectorAll('[data-nav]').forEach(b=>b.onclick=()=>{tab(b.dataset.nav==='workspace'?'history':b.dataset.nav);if(b.dataset.nav!=='workspace')document.querySelector('.bottom-panel').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});});$('sideFilter').onchange=()=>{state.page=0;renderOrders();};$('prevPage').onclick=()=>{state.page--;renderOrders();};$('nextPage').onclick=()=>{state.page++;renderOrders();};$('restoreReference').onclick=()=>{referenceForm();drawPrice();toast('Настройки восстановлены из эталона.');};$('gridForm').onsubmit=e=>{e.preventDefault();try{const f=getForm();if(f.mode==='unknown')throw Error('Режим Bybit не виден на скриншоте. Выберите режим для предположительного предпросмотра.');state.preview=true;formHints();drawPrice();$('formError').textContent='';toast('Предварительная сетка обновлена. Исторические сделки не пересчитаны.');}catch(e){$('formError').textContent=e.message;}};$('saveSettings').onclick=async()=>{try{const f=getForm();await api('/api/settings',f);toast('Параметры сохранены в проекте.');}catch(e){$('formError').textContent=e.message;}};['lower','upper','grids','investment','mode'].forEach(id=>$(id).addEventListener('input',formHints));['triggerEnabled','tpsl'].forEach(id=>$(id).onchange=toggleConditions);$('fee').onchange=loadView;$('volTimezone').onchange=loadVol;$('seasonGroup').onchange=drawSeason;$('download').onclick=download;$('importCsv').onclick=async()=>{const file=$('csvFile').files[0];if(!file){toast('Выберите CSV или ZIP с котировками.');return;}if(file.size>60_000_000){error('Файл больше 60 MB. Разделите его на части.');return;}try{$('importCsv').disabled=true;let result;if(file.name.toLowerCase().endsWith('.zip')){const query=new URLSearchParams({venue:state.profile.venue,symbol:state.profile.symbol,seconds:String(Number($('importPeriod').value)),name:file.name});const response=await fetch('/api/import?'+query.toString(),{method:'POST',headers:{'Content-Type':'application/zip'},body:file});result=await response.json();if(!response.ok)throw Error(result.error||`HTTP ${response.status}`);}else{result=await api('/api/import',{venue:state.profile.venue,symbol:state.profile.symbol,seconds:Number($('importPeriod').value),name:file.name,text:await file.text()});}toast(`Добавлено ${result.added} свечей.`);loadView();}catch(e){error(e.message);}finally{$('importCsv').disabled=false;}};}
function bindPanes(){for(const name of ['equity','drawdown']){const button=$('toggle'+name[0].toUpperCase()+name.slice(1));button.onclick=()=>setPaneCollapsed(name,!$(name+'Pane').classList.contains('collapsed'));setPaneCollapsed(name,localStorage.getItem('spotgrid-pane-'+name)==='closed');}}
async function start(){try{const data=await api('/api/bootstrap');state.profiles=data.profiles;$('strategy').innerHTML=state.profiles.filter(p=>p.venue==='binance').map(p=>`<option value="${p.id}">${esc(pairLabel(p))}</option>`).join('');bind();bindPanes();$('refreshHistory').onclick=refreshHistory;
document.querySelectorAll('[data-days]').forEach(button=>button.addEventListener('click',()=>{if(state.mode==='simulation'){state.mode='history';setModeButtons();metrics();}},{capture:true}));
$('resetChart').onclick=resetChartView;
const initialProfile=state.profiles.find(profile=>profile.venue==='binance')||state.profiles[0];setProfile(initialProfile.id);renderCatalog(data.catalog);}catch(e){error('Не удалось открыть данные: '+e.message);}}
function bindSpotSetup(){
  const grid=$('terminalGrid'),content=$('spotSetupContent'),button=$('toggleSpotSetup');
  const storageKey='spotgrid-setup-collapsed';
  const setCollapsed=collapsed=>{
    grid.classList.toggle('setup-collapsed',collapsed);
    content.classList.toggle('hidden',collapsed);
    const label=(collapsed?'Развернуть':'Свернуть')+' панель «Сетка спота»';
    button.setAttribute('aria-expanded',String(!collapsed));
    button.setAttribute('aria-label',label);
    button.title=label;
    button.firstElementChild.textContent=collapsed?'«':'»';
  };
  let collapsed=false;
  try{collapsed=localStorage.getItem(storageKey)==='true';}catch{/* Storage can be disabled. */}
  setCollapsed(collapsed);
  button.classList.remove('hidden');
  button.addEventListener('click',()=>{
    collapsed=!collapsed;
    setCollapsed(collapsed);
    try{localStorage.setItem(storageKey,String(collapsed));}catch{/* Keep the current in-page state. */}
    requestAnimationFrame(()=>{
      for(const plot of grid.querySelectorAll('.js-plotly-plot')){
        if(plot.clientWidth&&plot.clientHeight)Plotly.Plots.resize(plot);
      }
    });
  });
}
document.addEventListener('DOMContentLoaded',bindSpotSetup);
document.addEventListener('DOMContentLoaded',start);


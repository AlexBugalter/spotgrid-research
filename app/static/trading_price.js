'use strict';
let priceTV=null;
const tvTime=value=>Number(value);

function tradingVolumeRows(bars, upColor, downColor){
  return bars.map(bar=>bar.volume==null||!Number.isFinite(Number(bar.volume))
    ? {time:bar.t}
    : {time:bar.t,value:Number(bar.volume),color:bar.close>=bar.open?upColor:downColor});
}

function tradingEquityRows(points, seconds){
  const rows=[];
  const gaps=new Set();
  for(let index=1;index<points.length;index++){
    if(points[index].t-points[index-1].t>seconds*1.5)gaps.add(points[index].t);
  }
  for(const point of sampledEquityPoints(points,seconds)){
    // Accounting points are timestamped at candle close. Display them under that same candle.
    const time=Math.floor((point.t-1)/seconds)*seconds;
    if(gaps.has(point.t))rows.push({time:time-seconds});
    rows.push({...point,time});
  }
  return rows;
}

function tradingLowerBound(rows,time,key='t'){
  let left=0,right=rows.length;
  while(left<right){
    const middle=(left+right)>>1;
    if(rows[middle][key]<time)left=middle+1;
    else right=middle;
  }
  return left;
}

function tradingOutsideRuns(bars,bands){
  const runs=[];
  for(const band of bands){
    let run=null;
    for(let i=tradingLowerBound(bars,band.start);i<bars.length&&bars[i].t<band.end;i++){
      const bar=bars[i];
      const side=bar.close<band.lower?'below':bar.close>band.upper?'above':null;
      if(!side){run=null;continue;}
      const boundary=side==='below'?band.lower:band.upper;
      const deviation=Math.abs(bar.close/boundary-1)*100;
      if(!run||run.side!==side||bar.t!==run.end){
        run={start:bar.t,last:bar.t,end:bar.t,side,deviation:0};
        runs.push(run);
      }
      run.last=bar.t;
      run.end=bar.t+bar.seconds;
      run.deviation=Math.max(run.deviation,deviation);
    }
  }
  return runs.sort((a,b)=>a.start-b.start);
}

function updateTradingOutside(p,bars){
  const levels=gridLevels();
  const bands=zoneIsActive()&&zoneItems.length?zoneItems:(levels.length>1
    ? [{start:-Infinity,end:Infinity,lower:levels[0],upper:levels.at(-1)}]:[]);
  const key=JSON.stringify(bands.map(({start,end,lower,upper})=>[start,end,lower,upper]));
  if(p.outsideBars!==bars||p.outsideKey!==key){
    p.outsideBars=bars;
    p.outsideKey=key;
    p.hoveredExit=null;
    $('gridExitReadout').classList.add('hidden');
    p.outsideRuns=tradingOutsideRuns(bars,bands);
    p.outsideEndTimes=[];
    for(const run of p.outsideRuns)p.outsideEndTimes.push({end:Math.max(run.end,p.outsideEndTimes.at(-1)?.end||0)});
  }
}

function tradingBenchmarkRows(points,bars,anchor){
  if(!anchor)return [];
  return points.map(point=>{
    const index=tradingLowerBound(bars,point.time);
    const bar=bars[index];
    return bar?.t===point.time&&bar.t>=anchor.time
      ? {time:point.time,value:anchor.capital*bar.close/anchor.price}
      : {time:point.time};
  });
}

function tradingBenchmarkAnchor(p,view,bars){
  const simulation=state.mode==='simulation';
  const capital=Number(simulation?state.calculation?.config?.investment:state.profile?.investment);
  const launch=Number(simulation?view.start:state.profile?.start_utc);
  if(!view.equity?.length||!(capital>0)||!(launch>0))return null;
  const key=JSON.stringify([state.profile?.id,view.id,view.start,view.end,capital,launch]);
  if(p.benchmarkKey!==key){p.benchmarkKey=key;p.benchmarkAnchor=null;}
  if(!p.benchmarkAnchor&&(view.window_start??view.start)===view.start){
    const bar=bars[tradingLowerBound(bars,Math.max(view.start,launch))];
    if(bar?.open>0)p.benchmarkAnchor={time:bar.t,price:bar.open,capital};
  }
  return p.benchmarkAnchor;
}

function tradingCapitalComposition(point){
  const {value,cash}=point;
  if(!Number.isFinite(value)||value<=0||!Number.isFinite(cash))return null;
  const asset=value-cash;
  return {asset,cash,assetPercent:100*asset/value,cashPercent:100*cash/value};
}

function renderTradingPanes(p,view,bars){
  const L=window.LightweightCharts;
  const seconds=Number(view.display_seconds)||bars[0]?.seconds||60;
  const percentFormat={type:'custom',formatter:value=>num(value,2)+'%'};
  const capitalScale=original=>{
    const range=original()?.priceRange;
    return range?{priceRange:{minValue:Math.min(0,range.minValue),maxValue:Math.max(100,range.maxValue)}}:null;
  };
  const showCapital=$('showCapital').checked;
  const capitalAvailable=Boolean(view.equity?.length)&&view.equity.some(tradingCapitalComposition);
  $('capitalReadout').classList.toggle('hidden',!showCapital);
  $('capitalMissing').textContent=capitalAvailable?'':'Состав капитала доступен при наличии данных эквити и баланса.';
  const definitions=[
    {id:'volume',show:$('showVolume').checked&&p.hasVolume,
      height:95,series:[['volume',L.HistogramSeries,{priceFormat:{type:'volume'}}]]},
    {id:'equity',show:!$('equityPane').classList.contains('collapsed')&&view.equity?.length,
      height:145,series:[['value',L.LineSeries,{color:css('--accent')}],['cash',L.LineSeries,{color:'#55b8d5'}],['benchmark',L.LineSeries,{color:'#a887ec',lineStyle:L.LineStyle.Dashed,crosshairMarkerVisible:true}]]},
    {id:'capital',show:showCapital&&capitalAvailable,height:125,series:[
      ['assetShare',L.LineSeries,{color:css('--accent'),priceFormat:percentFormat,autoscaleInfoProvider:capitalScale}],
      ['cashShare',L.LineSeries,{color:'#55b8d5',priceFormat:percentFormat,autoscaleInfoProvider:capitalScale}],
    ]},
    {id:'drawdown',show:!$('drawdownPane').classList.contains('collapsed')&&view.equity?.length,
      height:110,series:[['drawdown',L.LineSeries,{color:'#ec6b72',priceFormat:{type:'custom',formatter:value=>num(value,2)+'%'}}]]},
  ];
  const visible=definitions.filter(item=>item.show);
  const layout=visible.map(item=>item.id).join(',');
  const chart=p.chart;
  const node=$('priceChart');
  if(layout!==p.paneLayout){
    for(let index=chart.panes().length-1;index>0;index--)chart.removePane(index);
    p.indicators={};
    const mainHeight=node.clientHeight-(p.extraHeight||0);
    let extraHeight=0;
    for(const item of visible){
      const pane=chart.addPane(true);
      pane.setStretchFactor(item.height);
      L.createTextWatermark(pane,{horzAlign:'left',vertAlign:'top',lines:[{
        text:{volume:'Объём',equity:'Эквити / баланс',drawdown:'Просадка',capital:'Состав капитала · %'}[item.id],color:css('--muted'),fontSize:12,
      }]});
      extraHeight+=item.height;
      for(const [key,type,options] of item.series){
        p.indicators[key]=pane.addSeries(type,{priceLineVisible:false,lastValueVisible:false,lineWidth:1,...options});
      }
    }
    node.style.setProperty('--extra-chart-height',extraHeight+'px');
    chart.panes()[0].setStretchFactor(mainHeight);
    p.extraHeight=extraHeight;
    p.paneLayout=layout;
    p.indicatorView=null;
    p.benchmarkVisible=null;
  }
  const showBenchmark=$('showBenchmark').checked;
  const anchor=tradingBenchmarkAnchor(p,view,bars);
  $('chartBenchmarkControl').classList.toggle('hidden',!anchor);
  const benchmark=p.indicators.benchmark;
  if(benchmark&&showBenchmark!==p.benchmarkVisible){
    benchmark.applyOptions({visible:showBenchmark});
    p.benchmarkVisible=showBenchmark;
    updateTradingReadout();
  }
  const accent=css('--accent');
  if(p.indicatorAccent!==accent||p.indicatorView!==view){
    p.indicators.value?.applyOptions({color:accent});
    p.indicators.assetShare?.applyOptions({color:accent});
    p.indicatorAccent=accent;
  }
  if(p.indicatorView===view)return;
  p.indicatorView=view;
  const {volume,value,cash,drawdown,assetShare,cashShare}=p.indicators;
  volume?.setData(tradingVolumeRows(bars,css('--green')+'88',css('--red')+'88'));
  const points=value||drawdown||assetShare?tradingEquityRows(view.equity,seconds):[];
  for(const [key,series] of Object.entries({value,cash,drawdown})){
    series?.setData(points.map(point=>Number.isFinite(point[key])?{time:point.time,value:point[key]}:{time:point.time}));
  }
  if(assetShare&&cashShare){
    const assetRows=[],cashRows=[];
    for(const point of points){
      const composition=tradingCapitalComposition(point);
      const row={time:point.time};
      assetRows.push(composition?{...row,value:composition.assetPercent,customValues:{amount:composition.asset}}:row);
      cashRows.push(composition?{...row,value:composition.cashPercent,customValues:{amount:composition.cash}}:row);
    }
    assetShare.setData(assetRows);
    cashShare.setData(cashRows);
  }
  benchmark?.setData(tradingBenchmarkRows(points,bars,anchor));
  p.lastCapital=new Map([assetShare,cashShare].filter(Boolean).map(series=>[series,series.data().at(-1)]));
  p.lastIndicators=new Map([value,cash,drawdown,benchmark].filter(Boolean).map(series=>[series,series.data().at(-1)?.value]));
  updateTradingReadout();
}

function updateTradingReadout(seriesData){
  const {value,cash,drawdown,benchmark,assetShare,cashShare}=priceTV.indicators;
  const valueAt=series=>seriesData?seriesData.get(series)?.value:priceTV.lastIndicators?.get(series);
  const display=(value,digits,suffix)=>Number.isFinite(value)?num(value,digits)+suffix:'—';
  const units=' '+quoteAsset();
  $('equityCursor').textContent=`Эквити ${display(valueAt(value),quoteDigits(),units)} · Баланс ${display(valueAt(cash),quoteDigits(),units)}`;
  if(benchmark&&priceTV.benchmarkVisible&&Number.isFinite(valueAt(benchmark))){
    $('equityCursor').textContent+=` · Купить и держать ${display(valueAt(benchmark),quoteDigits(),units)}`;
  }
  $('drawdownCursor').textContent=display(valueAt(drawdown),2,'%');
  const formatShare=(series,label)=>{
    if(!series)return '';
    const point=seriesData?seriesData.get(series):priceTV.lastCapital?.get(series);
    return point?.customValues?`${label} ${num(point.value,2)}% · ${num(point.customValues.amount,quoteDigits())}${units}`:`${label} —`;
  };
  $('capitalAsset').textContent=formatShare(assetShare,state.profile?.base_asset||'Актив');
  $('capitalCash').textContent=formatShare(cashShare,quoteAsset());
}

function tradingMeasurement(start,end){
  return {delta:end.price-start.price,percent:start.price?(end.price/start.price-1)*100:null,
    seconds:Math.abs(end.time-start.time),bars:Math.abs(end.index-start.index)};
}

function setTradingMeasure(active, clear=true){
  const p=priceTV;
  p.measuring=active;
  if(clear)p.measurePoints=[];
  $('chartMeasure').classList.toggle('active',active);
  $('chartMeasure').setAttribute('aria-pressed',String(active));
  if(active){
    cancelTradingDrawing();
    if(zoneDrawing)zoneDrawState(false);
  }
  updateTradingZones();
}

function nearestTradingCandle(bars,time){
  let low=0,high=bars.length;
  while(low<high){const middle=(low+high)>>1;if(bars[middle].t<time)low=middle+1;else high=middle;}
  if(low===0)return 0;
  if(low===bars.length)return bars.length-1;
  return time-bars[low-1].t<=bars[low].t-time?low-1:low;
}
function tradingNavigationRange(count,index,anchor,width){
  const span=Math.min(count,Math.max(1,Math.round(width)||1500));
  if(anchor==='start')return {from:0,to:span};
  if(anchor==='end')return {from:count-1+8-span,to:count-1+8};
  const from=Math.min(Math.max(0,Math.round(index-span/2)),Math.max(0,count-1+8-span));
  return {from,to:from+span};
}
function jumpTradingPrice(anchor='center'){
  const bars=chartView()?.candles||[];
  if(!priceTV||!bars.length){toast('Нет загруженных свечей для перехода.');return false;}
  let index=anchor==='start'?0:bars.length-1;
  if(anchor==='center'){
    const input=document.getElementById('chartJumpDate');
    const time=Date.parse(input.value+'Z')/1000;
    if(!Number.isFinite(time)){toast('Укажите дату и время в UTC.');input.focus();return false;}
    if(time<bars[0].t||time>bars.at(-1).t+bars.at(-1).seconds){toast('Дата за пределами загруженной истории.');input.focus();return false;}
    index=nearestTradingCandle(bars,time);
  }
  const scale=priceTV.chart.timeScale(),visible=scale.getVisibleLogicalRange();
  const width=visible?.to-visible?.from||Math.min(1500,bars.length);
  scale.setVisibleLogicalRange(tradingNavigationRange(bars.length,index,anchor,width));
  document.getElementById('chartJumpDate').value=new Date(bars[index].t*1000).toISOString().slice(0,16);
  document.getElementById('priceChart').focus({preventScroll:true});
  return true;
}
function ensureTradingPrice(){
  if(priceTV)return priceTV;
  const node=document.getElementById('priceChart'),L=window.LightweightCharts;
  const chart=L.createChart(node,{autoSize:true,
    layout:{background:{type:'solid',color:css('--chart')},textColor:css('--muted'),attributionLogo:false},
    grid:{vertLines:{color:css('--line')},horzLines:{color:css('--line')}},
    crosshair:{mode:L.CrosshairMode.Normal},
    rightPriceScale:{borderColor:css('--line'),scaleMargins:{top:.08,bottom:.08}},
    timeScale:{borderColor:css('--line'),timeVisible:true,secondsVisible:true,rightOffset:8,minBarSpacing:.001},
    handleScroll:{mouseWheel:true,pressedMouseMove:true},handleScale:{mouseWheel:true,axisPressedMouseMove:true}});
  const series=chart.addSeries(L.CandlestickSeries,{upColor:css('--green'),downColor:css('--red'),
    borderVisible:false,wickUpColor:css('--green'),wickDownColor:css('--red'),priceLineVisible:false});
  const markers=L.createSeriesMarkers(series,[]);
  const overlay=document.createElementNS('http://www.w3.org/2000/svg','svg');
  overlay.setAttribute('class','tv-zone-overlay');node.appendChild(overlay);
  priceTV={chart,series,markers,overlay,source:null,syncing:false,indicators:{},measurePoints:[]};
  const measure=$('chartMeasure');
  node.classList.add('has-trading-panes');
  for(const id of ['equityPane','drawdownPane'])$(id).classList.add('trading-pane-controls');
  $('chartVolumeControl').classList.remove('hidden');
  measure.classList.remove('hidden');
  measure.onclick=()=>setTradingMeasure(!priceTV.measuring);
  $('showVolume').onchange=drawPrice;
  $('showBenchmark').onchange=drawPrice;
  $('chartCapitalControl').classList.remove('hidden');
  const capitalToggle=$('showCapital');
  try{capitalToggle.checked=localStorage.getItem('spotgrid-show-capital')!=='false';}catch{/* Use the default. */}
  capitalToggle.onchange=()=>{
    try{localStorage.setItem('spotgrid-show-capital',String(capitalToggle.checked));}catch{/* Keep the current state. */}
    drawPrice();
  };
  $('chartOutsideControl').classList.remove('hidden');
  $('showOutsideGrid').onchange=()=>{
    priceTV.hoveredExit=null;
    $('gridExitReadout').classList.add('hidden');
    updateTradingZones();
  };
  $('closeTradeCard').onclick=()=>showTradingExecution(null);
  chart.subscribeClick(param=>{
    if(!priceTV.measuring&&!zoneDrawing)showTradingExecution(priceTV.markerTrades?.get(param.hoveredObjectId)||null);
  });
  bindTradingDrawings();
  const paneObserver=new ResizeObserver(()=>requestAnimationFrame(updateTradingZones));
  const mainPane=chart.panes()[0].getHTMLElement();
  if(mainPane)paneObserver.observe(mainPane);
  chart.timeScale().subscribeSizeChange(()=>requestAnimationFrame(updateTradingZones));
  node.addEventListener('pointerdown',()=>node.focus({preventScroll:true}),true);
  node.addEventListener('keydown',event=>{
    if(event.target.closest('a,button,input,select,textarea,[contenteditable]'))return;
    if(event.key==='Escape'&&$('chartDrawingTool').value){cancelTradingDrawing();return;}
    if(event.key==='Escape'&&(priceTV.measuring||priceTV.measurePoints.length)){
      setTradingMeasure(false);return;
    }
    if(event.key==='Home'||event.key==='End'){
      event.preventDefault();jumpTradingPrice(event.key==='Home'?'start':'end');
    }
  });
  document.getElementById('chartJumpGo').onclick=()=>jumpTradingPrice('center');
  document.getElementById('chartGoStart').onclick=()=>jumpTradingPrice('start');
  document.getElementById('chartGoEnd').onclick=()=>jumpTradingPrice('end');
  document.getElementById('chartJumpDate').addEventListener('keydown',event=>{
    if(event.key==='Enter'){event.preventDefault();jumpTradingPrice('center');}
  });
  let gesture=null;
  const coords=e=>{
    const bounds=overlay.getBoundingClientRect();
    const {width,height}=chart.paneSize(0);
    return {x:(e.clientX-bounds.left)*width/(bounds.width||1),
      y:(e.clientY-bounds.top)*height/(bounds.height||1)};
  };
  overlay.addEventListener('pointerdown',e=>{
    if(acceptTradingDrawing(coords(e))){e.preventDefault();return;}
    if(!zoneDrawing&&!priceTV.measuring&&beginDrawingObjectDrag(e,coords(e),overlay))return;
    if(priceTV.measuring){
      const point=coords(e),time=chart.timeScale().coordinateToTime(point.x);
      const price=series.coordinateToPrice(point.y);
      const bars=chartView().candles;
      if(time==null||price==null||!bars.length)return;
      const index=nearestTradingCandle(bars,Number(time));
      priceTV.measurePoints.push({time:bars[index].t,price,index});
      if(priceTV.measurePoints.length===2)setTradingMeasure(false,false);
      else updateTradingZones();
      e.preventDefault();return;
    }
    const target=e.target,raw=target.getAttribute('data-zone'),zone=raw===null?null:Number(raw);
    if(!zoneDrawing&&!Number.isInteger(zone))return;
    const point=coords(e);
    gesture={start:point,current:point,index:Number.isInteger(zone)&&zoneItems[zone]?zone:null,
      corner:target.getAttribute('data-corner')||'move',drawing:zoneDrawing};
    overlay.setPointerCapture(e.pointerId);e.preventDefault();
  });
  overlay.addEventListener('pointermove',e=>{
    if(moveDrawingObject(e,coords(e)))return;
    if(gesture)gesture.current=coords(e);
  });
  overlay.addEventListener('pointercancel',e=>finishDrawingObjectDrag(e,true));
  overlay.addEventListener('lostpointercapture',e=>finishDrawingObjectDrag(e,true));
  overlay.addEventListener('pointerup',e=>{
    if(finishDrawingObjectDrag(e,false))return;
    if(!gesture)return;
    const g=gesture;gesture=null;const end=coords(e),timeScale=chart.timeScale();
    const t0=timeScale.coordinateToTime(g.start.x),t1=timeScale.coordinateToTime(end.x);
    const p0=series.coordinateToPrice(g.start.y),p1=series.coordinateToPrice(end.y);
    if([t0,t1,p0,p1].some(value=>value===null))return;
    let shape={x0:iso(Number(t0)),x1:iso(Number(t1)),y0:p0,y1:p1};
    if(g.index!==null){
      const z=zoneItems[g.index];if(!z)return;
      if(g.corner==='move'){
        const dt=Number(t1)-Number(t0),dp=p1-p0;
        shape={x0:iso(z.start+dt),x1:iso(z.end+dt),y0:z.lower+dp,y1:z.upper+dp};
      }else{
        const edge=g.corner;
        shape={x0:iso(edge.includes('l')?Number(t1):z.start),x1:iso(edge.includes('r')?Number(t1):z.end),
          y0:edge.includes('b')?p1:z.lower,y1:edge.includes('t')?p1:z.upper};
      }
    }
    const parsed=zoneReadShape(shape);if(!parsed)return;
    if(g.index===null){if(zoneItems.length>=24)return;zoneItems.push(parsed);zoneActiveIndex=zoneItems.length-1;}
    else {zoneItems[g.index]={...parsed,intervals:zoneItems[g.index].intervals};zoneActiveIndex=g.index;}
    zoneActive=true;zonePersist();zoneRevision++;zoneResult=null;
    document.getElementById('zoneResults').classList.add('hidden');
    zoneSyncActiveToForm();zoneRenderRows();zoneDrawState(false);drawPrice();zoneSchedule();
  });
  chart.subscribeCrosshairMove(param=>{
    const bars=chartView()?.candles||[];
    if(!bars.length)return;
    updateTradingExitReadout(param.time);
    const index=param.time===undefined?bars.length-1:nearestTradingCandle(bars,Number(param.time));
    if(index!==priceTV.cursorIndex||priceTV.cursorTime!==param.time){
      priceTV.cursorIndex=index;
      priceTV.cursorTime=param.time;
      updateCandleReadout(bars,index);
      updateTradingReadout(param.time===undefined?undefined:param.seriesData);
    }
  });
  chart.timeScale().subscribeVisibleTimeRangeChange(range=>{
    if(!range||priceTV?.syncing)return;
    if(!Number.isFinite(Number(range.from))||!Number.isFinite(Number(range.to)))return;
    const next=[iso(Number(range.from)),iso(Number(range.to))];
    if(rangesEqual(next,state.chartRange))return;
    state.chartRange=next;
    scheduleChartDetail(next,chartView());
    requestAnimationFrame(updateTradingZones);
  });
  return priceTV;
}
function syncTradingPriceRange(range){
  if(!priceTV||!range)return;
  const from=plotTimestamp(range[0]),to=plotTimestamp(range[1]);
  if(!Number.isFinite(from)||!Number.isFinite(to)||to<=from)return;
  const current=priceTV.chart.timeScale().getVisibleRange();
  if(current&&Math.abs(Number(current.from)-from)<1&&Math.abs(Number(current.to)-to)<1)return;
  priceTV.syncing=true;
  try{priceTV.chart.timeScale().setVisibleRange({from:tvTime(from),to:tvTime(to)});}
  finally{priceTV.syncing=false;requestAnimationFrame(updateTradingZones);}
}
function renderPriceLightweight(view,bars){
  const p=ensureTradingPrice();
  p.chart.applyOptions({layout:{background:{type:'solid',color:css('--chart')},textColor:css('--muted')},
    grid:{vertLines:{color:css('--line')},horzLines:{color:css('--line')}}});
  // A year of one-minute bars remains in the series. Only the initial viewport is bounded.
  const last=bars.at(-1),firstVisible=bars[Math.max(0,bars.length-1500)];
  const desiredRange=state.chartRange||(last&&firstVisible?[iso(firstVisible.t),iso(last.t+last.seconds)]:chartDefaultRange(view));
  if(!state.chartRange)state.chartRange=desiredRange;
  loadTradingDrawings();
  const dataChanged=p.source!==bars;
  p.syncing=true;
  try{
    if(dataChanged){
      p.hasVolume=bars.some(bar=>bar.volume!=null&&Number.isFinite(Number(bar.volume)));
      p.series.setData(bars.map(b=>({time:b.t,open:b.open,high:b.high,low:b.low,close:b.close})));
    }
    renderTradingPanes(p,view,bars);
  }finally{p.syncing=false;}
  if(dataChanged){
    p.source=bars;
    p.cursorIndex=null;
    p.cursorTime=undefined;
    p.selectedTrade=null;
    $('chartTradeCard').classList.add('hidden');
    $('gridExitReadout').classList.add('hidden');
    setTradingMeasure(false);
    if(bars.length){
      syncTradingPriceRange(desiredRange);
      updateCandleReadout(bars,bars.length-1);
      const input=document.getElementById('chartJumpDate');
      input.min=new Date(bars[0].t*1000).toISOString().slice(0,16);
      input.max=new Date(last.t*1000).toISOString().slice(0,16);
      if(document.activeElement!==input)input.value=input.max;
    }else document.getElementById('candleReadout').classList.add('hidden');
  }else syncTradingPriceRange(desiredRange);
  updateTradingOutside(p,bars);
  const markers=tradingMarkers(view,bars);
  p.markerTrades=new Map(markers.map(marker=>[marker.id,marker]));
  if(p.selectedTrade&&p.markerTrades.get(p.selectedTrade.id)?.execution!==p.selectedTrade.execution)showTradingExecution(null);
  p.markers.setMarkers(markers.map(({execution,...marker})=>marker));
  updateTradingZones();
}
function tradingMarkers(view,bars){
  if(!document.getElementById('showTrades').checked||!bars.length)return [];
  const active=typeof zoneIsActive==='function'&&zoneIsActive();
  const rows=active?(zoneResult?.policies?.[document.getElementById('zonePolicy').value]?.trades||[]):(view.orders||[]);
  const first=bars[0].t,last=bars.at(-1).t,step=Number(view.display_seconds)||60;
  return rows.filter(r=>Number(r.quantity)>0&&r.t>=first&&r.t<last+step)
    .map((r,index)=>({id:'execution-'+index,execution:r,time:Math.max(first,Math.min(last,Math.floor(r.t/step)*step)),position:r.side==='BUY'?'belowBar':'aboveBar',
      color:r.side==='BUY'?css('--green'):css('--red'),shape:r.side==='BUY'?'arrowUp':'arrowDown',text:''}))
    .sort((a,b)=>a.time-b.time);
}
function showTradingExecution(marker){
  priceTV.selectedTrade=marker;
  const card=$('chartTradeCard');
  card.classList.toggle('hidden',!marker);
  if(marker){
    const row=marker.execution;
    $('chartTradeTitle').textContent=`${row.side==='BUY'?'Покупка':'Продажа'} · ${row.simulated||row.kind?'Симуляция':'Архив'}`;
    const fields=[
      ['Время',utc(row.t)+' UTC'],
      ['Цена',priceNum(row.price)+' '+quoteAsset()],
      ['Объём',num(row.quantity,8)+' '+(state.profile?.base_asset||'')],
      ['Комиссия',row.fee_amount!=null?`${num(row.fee_amount,8)} ${row.fee_asset||''}`:'Нет в источнике'],
    ];
    if(Number(row.limit_price)>0&&(!row.simulated||row.kind==='grid'))fields.push(['Лимитная цена',priceNum(row.limit_price)+' '+quoteAsset()]);
    if(Number.isFinite(row.cycle_pnl))fields.push(['Прибыль цикла после комиссии',num(row.cycle_pnl,quoteDigits())+' '+quoteAsset()]);
    if(row.id)fields.push(['Ордер',row.id]);
    $('chartTradeDetails').replaceChildren(...fields.map(([label,value])=>{
      const field=document.createElement('div');
      const term=document.createElement('dt'),description=document.createElement('dd');
      term.textContent=label;description.textContent=value;field.append(term,description);
      return field;
    }));
  }
  updateTradingZones();
}

function updateTradingExitReadout(time){
  const output=$('gridExitReadout');
  const p=priceTV;
  const index=tradingLowerBound(p.outsideEndTimes||[],Number(time)+1,'end');
  const run=p.outsideRuns?.[index];
  const visible=$('showOutsideGrid').checked&&time!==undefined&&run&&time>=run.start&&time<run.end;
  const current=visible?run:null;
  if(p.hoveredExit===current)return;
  p.hoveredExit=current;
  output.classList.toggle('hidden',!visible);
  if(visible)output.textContent=`${run.side==='above'?'Выше':'Ниже'} сетки · ${num((run.end-run.start)/3600,3)} ч · отклонение до ${num(run.deviation,2)}%`;
}

function tradingPoint(time,price){
  if(!priceTV)return null;
  const x=priceTV.chart.timeScale().timeToCoordinate(time),y=priceTV.series.priceToCoordinate(price);
  return x===null||y===null?null:{x,y};
}
function updateTradingZones(){
  if(!priceTV)return;
  const p=priceTV,svg=p.overlay,{width,height}=p.chart.paneSize(0);
  svg.setAttribute('width',width);
  svg.setAttribute('height',height);
  svg.setAttribute('viewBox',`0 0 ${width} ${height}`);
  svg.replaceChildren();
  const add=(name,attrs)=>{const el=document.createElementNS('http://www.w3.org/2000/svg',name);for(const [key,value] of Object.entries(attrs))el.setAttribute(key,String(value));svg.appendChild(el);return el;};
  const active=typeof zoneIsActive==='function'&&zoneIsActive();
  if($('showOutsideGrid').checked&&p.outsideRuns?.length){
    const scale=p.chart.timeScale(),range=scale.getVisibleRange();
    if(range){
      const first=tradingLowerBound(p.outsideEndTimes,Number(range.from)+1,'end');
      const halfStep=Math.max(.5,scale.options().barSpacing/2);
      let lastPixel=-1;
      for(let i=first;i<p.outsideRuns.length;i++){
        const run=p.outsideRuns[i];
        if(run.start>Number(range.to))break;
        const x1=scale.timeToCoordinate(run.start),x2=scale.timeToCoordinate(run.last);
        if(x1===null||x2===null)continue;
        const left=Math.max(0,Math.floor(x1-halfStep)),right=Math.min(width,x2+halfStep);
        if(right<=left||Math.ceil(right)<=lastPixel)continue;
        add('rect',{x:left,y:0,width:right-left,height,fill:run.side==='above'?css('--green'):css('--red'),'fill-opacity':.12});
        lastPixel=Math.ceil(right);
      }
    }
  }
  if(document.getElementById('showGrid').checked){
    if(active&&zoneItems.length){
      const geometric=$('mode').value==='geometric';
      for(const zone of zoneItems){
        let lastLabel=-Infinity;
        for(let index=zone.intervals;index>=0;index--){
          const fraction=index/zone.intervals;
          const level=geometric?zone.lower*(zone.upper/zone.lower)**fraction:zone.lower+(zone.upper-zone.lower)*fraction;
          const a=tradingPoint(zone.start,level),b=tradingPoint(zone.end,level);
          if(!a||!b||a.y<0||a.y>height||b.x<0||a.x>width)continue;
          add('line',{x1:a.x,x2:b.x,y1:a.y,y2:b.y,stroke:'#a66ae366','stroke-dasharray':'5 5'});
          if(a.y>=15&&a.y-lastLabel>=16&&Math.min(width,b.x)-Math.max(0,a.x)>70){
            add('text',{x:Math.min(width,b.x)-6,y:a.y-3,fill:'#a66ae3','font-size':11,'text-anchor':'end'}).textContent=priceNum(level);
            lastLabel=a.y;
          }
        }
      }
    }
    else{
      const last=chartView()?.candles.at(-1)?.close;
      const levels=gridLevels();
      let lastLabel=-Infinity;
      for(const level of levels.slice().reverse()){
        const y=p.series.priceToCoordinate(level);
        if(y===null||y<0||y>height)continue;
        const color=css(level<=last?'--green':'--red');
        add('line',{x1:0,x2:width,y1:y,y2:y,stroke:color,'stroke-opacity':.45,'stroke-dasharray':'6 5'});
        if(y>=15&&y-lastLabel>=16){
          add('text',{x:width-6,y:y-3,fill:color,'font-size':11,'text-anchor':'end'}).textContent=priceNum(level);
          lastLabel=y;
        }
      }
    }
  }
  if(active)zoneItems.forEach((z,i)=>{
    const a=tradingPoint(z.start,z.upper),b=tradingPoint(z.end,z.lower);if(!a||!b)return;
    const x=Math.min(a.x,b.x),y=Math.min(a.y,b.y),w=Math.abs(b.x-a.x),h=Math.abs(b.y-a.y);
    const rect=add('rect',{x,y,width:w,height:h,fill:'#a66ae326',stroke:'#a66ae3','stroke-width':2,'data-zone':i});
    rect.style.pointerEvents='all';rect.style.cursor='move';
    add('text',{x:x+5,y:y+15,fill:'#ddb4ff','font-size':11}).textContent=`Зона ${i+1} · ${priceNum(z.lower)}–${priceNum(z.upper)}`;
    for(const [cx,cy,corner] of [[x,y,'tl'],[x+w,y,'tr'],[x,y+h,'bl'],[x+w,y+h,'br']]){
      const handle=add('circle',{cx,cy,r:5,fill:'#181c22',stroke:'#a66ae3','stroke-width':2,'data-zone':i,'data-corner':corner});
      handle.style.pointerEvents='all';handle.style.cursor='nwse-resize';
    }
  });
  const selected=p.selectedTrade;
  if(selected?.execution.cycle_id){
    for(const peer of p.markerTrades.values()){
      if(peer.execution.cycle_id!==selected.execution.cycle_id||peer.execution.side===selected.execution.side)continue;
      const a=tradingPoint(selected.time,Number(selected.execution.price)),b=tradingPoint(peer.time,Number(peer.execution.price));
      if(a&&b)add('line',{x1:a.x,y1:a.y,x2:b.x,y2:b.y,stroke:css('--accent'),'stroke-width':2,'stroke-dasharray':'5 3'});
      break;
    }
  }
  const [start,end]=p.measurePoints;
  const result=$('chartMeasureResult');
  if(start){
    const a=tradingPoint(start.time,start.price);
    const b=end&&tradingPoint(end.time,end.price);
    const accent=css('--accent');
    if(a&&b)add('line',{x1:a.x,y1:a.y,x2:b.x,y2:b.y,stroke:accent,'stroke-width':2});
    for(const point of [a,b])if(point)add('circle',{cx:point.x,cy:point.y,r:4,fill:accent});
  }
  if(end){
    const span=tradingMeasurement(start,end);
    const sign=span.delta>0?'+':'';
    const relative=span.percent===null?'':` (${sign}${num(span.percent,2)}%)`;
    result.textContent=`${sign}${priceNum(span.delta)} ${quoteAsset()}${relative} · ${num(span.seconds/3600,3)} ч · ${span.bars} свеч.`;
  }else result.textContent=start?'Выберите вторую точку':'Выберите две точки на графике · Esc для отмены';
  result.classList.toggle('hidden',!p.measuring&&!end);
  renderTradingDrawings(add,width,height);
  svg.style.pointerEvents=p.measuring||zoneDrawing||$('chartDrawingTool').value?'auto':'none';
}

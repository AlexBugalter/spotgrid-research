'use strict';
let priceTV=null;
const tvTime=value=>Number(value);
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
  priceTV={chart,series,markers,overlay,source:null,levels:[],syncing:false};
  node.addEventListener('pointerdown',()=>node.focus({preventScroll:true}),true);
  node.addEventListener('keydown',event=>{
    if(event.target.closest('a,button,input,select,textarea,[contenteditable]'))return;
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
  const coords=e=>{const r=overlay.getBoundingClientRect();return {x:e.clientX-r.left,y:e.clientY-r.top};};
  overlay.addEventListener('pointerdown',e=>{
    const target=e.target,raw=target.getAttribute('data-zone'),zone=raw===null?null:Number(raw);
    if(!zoneDrawing&&!Number.isInteger(zone))return;
    const point=coords(e);
    gesture={start:point,current:point,index:Number.isInteger(zone)&&zoneItems[zone]?zone:null,
      corner:target.getAttribute('data-corner')||'move',drawing:zoneDrawing};
    overlay.setPointerCapture(e.pointerId);e.preventDefault();
  });
  overlay.addEventListener('pointermove',e=>{if(!gesture)return;gesture.current=coords(e);});
  overlay.addEventListener('pointerup',e=>{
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
    if(!param.time)return;
    const bars=chartView()?.candles||[];
    let low=0,high=bars.length;
    while(low<high){const mid=(low+high)>>1;if(bars[mid].t<Number(param.time))low=mid+1;else high=mid;}
    if(low<bars.length)updateCandleReadout(bars,low);
  });
  chart.timeScale().subscribeVisibleTimeRangeChange(range=>{
    if(!range||priceTV?.syncing)return;
    if(!Number.isFinite(Number(range.from))||!Number.isFinite(Number(range.to)))return;
    const next=[iso(Number(range.from)),iso(Number(range.to))];
    if(rangesEqual(next,state.chartRange))return;
    state.chartRange=next;
    for(const id of ['equityChart','drawdownChart']){
      const peer=document.getElementById(id);
      if(peer?._fullLayout)Plotly.relayout(peer,{'xaxis.range':next});
    }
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
  if(p.source!==bars){
    p.source=bars;
    p.syncing=true;
    try{p.series.setData(bars.map(b=>({time:b.t,open:b.open,high:b.high,low:b.low,close:b.close})));}
    finally{p.syncing=false;}
    if(bars.length){
      syncTradingPriceRange(desiredRange);
      updateCandleReadout(bars,bars.length-1);
      const input=document.getElementById('chartJumpDate');
      input.min=new Date(bars[0].t*1000).toISOString().slice(0,16);
      input.max=new Date(last.t*1000).toISOString().slice(0,16);
      if(document.activeElement!==input)input.value=input.max;
    }else document.getElementById('candleReadout').classList.add('hidden');
  }else syncTradingPriceRange(desiredRange);
  p.markers.setMarkers(tradingMarkers(view,bars));
  updateTradingZones();
}
function tradingMarkers(view,bars){
  if(!document.getElementById('showTrades').checked||!bars.length)return [];
  const active=typeof zoneIsActive==='function'&&zoneIsActive();
  const rows=active?(zoneResult?.policies?.[document.getElementById('zonePolicy').value]?.trades||[]):(view.orders||[]);
  const first=bars[0].t,last=bars.at(-1).t,step=Number(view.display_seconds)||60;
  return rows.filter(r=>Number(r.quantity)>0&&r.t>=first&&r.t<=last+step)
    .map(r=>({time:Math.max(first,Math.min(last,Math.floor(r.t/step)*step)),position:r.side==='BUY'?'belowBar':'aboveBar',
      color:r.side==='BUY'?css('--green'):css('--red'),shape:r.side==='BUY'?'arrowUp':'arrowDown',text:''}))
    .sort((a,b)=>a.time-b.time);
}
function tradingPoint(time,price){
  if(!priceTV)return null;
  const x=priceTV.chart.timeScale().timeToCoordinate(time),y=priceTV.series.priceToCoordinate(price);
  return x===null||y===null?null:{x,y};
}
function updateTradingZones(){
  if(!priceTV)return;
  const p=priceTV,svg=p.overlay,node=document.getElementById('priceChart');
  svg.setAttribute('viewBox',`0 0 ${node.clientWidth} ${node.clientHeight}`);
  svg.replaceChildren();
  const add=(name,attrs)=>{const el=document.createElementNS('http://www.w3.org/2000/svg',name);for(const [key,value] of Object.entries(attrs))el.setAttribute(key,String(value));svg.appendChild(el);return el;};
  const active=typeof zoneIsActive==='function'&&zoneIsActive();
  if(document.getElementById('showGrid').checked){
    if(active&&zoneItems.length){for(const zone of zoneItems){for(let i=0;i<=zone.intervals;i++){
      const level=document.getElementById('mode').value==='geometric'?zone.lower*(zone.upper/zone.lower)**(i/zone.intervals):zone.lower+(zone.upper-zone.lower)*i/zone.intervals;
      const a=tradingPoint(zone.start,level),b=tradingPoint(zone.end,level);if(a&&b)add('line',{x1:a.x,x2:b.x,y1:a.y,y2:b.y,stroke:'#a66ae366','stroke-dasharray':'5 5'});
    }}}
    else for(const level of gridLevels()){const y=p.series.priceToCoordinate(level);if(y!==null)add('line',{x1:0,x2:node.clientWidth,y1:y,y2:y,stroke:'#f6465d66','stroke-dasharray':'6 5'});}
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
  svg.style.pointerEvents=typeof zoneDrawing==='boolean'&&zoneDrawing?'auto':'none';
}

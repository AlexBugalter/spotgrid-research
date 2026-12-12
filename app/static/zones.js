'use strict';

let zoneItems=[],zoneDrawing=false,zoneResult=null,zoneJob=null,zoneRevision=0;
let zoneTimer=null,zonePollTimer=null,zoneCancelRequested=false;
let zoneIgnoreRelayout=false,zoneActive=false,zoneActiveIndex=0,zoneSyncingForm=false,zoneFormSignature=null;
const zoneSeconds=()=>Number(chartView()?.base_seconds)||60;
const zoneKey=()=>state.profile?`${state.profile.venue}-${state.profile.symbol}`:'';
const zoneDate=t=>new Date(t*1000).toISOString().slice(0,19);
const zoneLabel=t=>utc(t)+' UTC';

function zonePersist(){if(zoneKey()){
  localStorage.setItem('spotgrid-zones-'+zoneKey(),JSON.stringify(zoneItems));
  localStorage.setItem('spotgrid-zone-active-'+zoneKey(),String(zoneActiveIndex));
  localStorage.removeItem('spotgrid-zones-last-'+zoneKey());
}}
function zoneMessage(message,problem=false){const node=$('zoneMessage');node.textContent=message;node.classList.toggle('negative',problem);}
function zoneIsActive(){return zoneActive;}
function zoneMetricsActive(){return zoneActive;}
function zoneRenderSummary(){
  const quote=quoteAsset(),policyName=$('zonePolicy')?.value||'liquidate';
  const label=policyName==='liquidate'?'Продажа base':'Перенос активов';
  const result=zoneResult?.policies?.[policyName],m=result?.metrics;
  // Older saved zone results may omit initial_equity from policy metrics.
  // The normalized run settings retain the exact starting quote capital.
  const investmentCandidates=[m?.initial_equity,zoneResult?.settings?.investment,$('investment')?.value];
  const investment=investmentCandidates.map(Number).find(Number.isFinite);
  const items=[
    ['Начальный капитал',Number.isFinite(investment)?money(investment,quote):null,quote,false],
    ['Общий PnL',m?.total_pnl??null,quote,true],
    ['Все комиссии, включая переходы',m?.fees_quote??null,quote,false],
    ['Макс. просадка по закрытиям',m?.max_close_drawdown_pct??null,'%',false],
    ['Конечный капитал',m?.final_equity??null,quote,false]
  ];
  $('metricsTitle').textContent='Показатели зонного исследования';
  $('metrics').innerHTML=items.map(([name,value,unit,signed])=>{
    const shown=value===null?'—':unit==='%'?num(value,2)+' %':money(value,quote)+' '+unit;
    return `<div><div class="metric-label">${name}</div><div class="metric-value ${signed&&value!==null?(Number(value)>=0?'positive':'negative'):''}">${shown}</div><div class="metric-sub">${value===null?'Рассчитайте выбранные зоны':unit}</div></div>`;
  }).join('');
  const policyLabel=policyName==='liquidate'?'Продажа base':'Перенос активов';
  $('snapshotLabel').textContent=`Общий итог · ${zoneItems.length} ${zoneItems.length===1?'зона':'зон'} · ${policyLabel}${m?'':' · расчёт не завершён'}`;
}
function zoneFormState(){return JSON.stringify(['lower','upper','grids','investment','mode','fee','takerFee','marketSlippage',
  'quoteReserve','baseReserve','executionPath','finishMode','triggerEnabled','triggerPrice','tpsl','takeProfit','stopLoss','sellOnStop']
  .map(id=>{const el=$(id);return el?.type==='checkbox'?el.checked:el?.value;}));}
function zoneSyncActiveToForm(){
  const zone=zoneItems[zoneActiveIndex];if(!zone)return;
  const source=zoneResult?.settings||{},fields={lower:zone.lower,upper:zone.upper,grids:zone.intervals,
    investment:source.investment,mode:source.mode,fee:source.fee_pct,takerFee:source.taker_fee_pct,
    marketSlippage:source.slippage_bps,quoteReserve:source.reserve_pct,baseReserve:source.base_reserve_orders,
    executionPath:source.path,finishMode:source.end_mode};
  zoneSyncingForm=true;
  try{
    for(const [id,value] of Object.entries(fields))if(value!==undefined&&value!==null&&$(id))$(id).value=value;
    if(source.trailing_up!==undefined)$('trailing').checked=source.trailing_up===true;
    if(source.trigger_price!==undefined){$('triggerEnabled').checked=source.trigger_price!==null;$('triggerPrice').value=source.trigger_price||'';}
    if(source.take_profit!==undefined||source.stop_loss!==undefined){
      $('tpsl').checked=source.take_profit!==null||source.stop_loss!==null;
      $('takeProfit').value=source.take_profit||'';$('stopLoss').value=source.stop_loss||'';
    }
    if(source.sell_all_on_stop!==undefined)$('sellOnStop').checked=source.sell_all_on_stop===true;
    toggleConditions();if(typeof formHints==='function')formHints();
  }finally{zoneSyncingForm=false;}
  zoneFormSignature=zoneFormState();
}
function zoneDeactivate(){
  zoneRevision++;zoneActive=false;zoneDrawing=false;zoneResult=null;clearTimeout(zoneTimer);
  if(zoneKey())localStorage.removeItem('spotgrid-zones-last-'+zoneKey());
  $('zoneResults').classList.add('hidden');zoneDrawState(false);
  if(typeof metrics==='function')metrics();
}
function zoneSelectActive(index){
  if(!Number.isInteger(index)||!zoneItems[index])return;
  zoneActive=true;zoneActiveIndex=index;zoneSyncActiveToForm();zoneRenderRows();drawPrice();
  if(zoneResult)zoneMessage(`Активна зона ${index+1}; параметры справа соответствуют ей.`);
}
function zoneFormParametersChanged(){
  if(zoneSyncingForm||!zoneActive||!zoneItems[zoneActiveIndex])return;
  const nextSignature=zoneFormState();if(nextSignature===zoneFormSignature)return;
  const values={lower:Number($('lower').value),upper:Number($('upper').value),intervals:Number($('grids').value)};
  if(!Number.isFinite(values.lower+values.upper+values.intervals)||values.lower<=0||values.upper<=values.lower||!Number.isInteger(values.intervals))return;
  const zone=zoneItems[zoneActiveIndex],gridChanged=zone.lower!==values.lower||zone.upper!==values.upper||zone.intervals!==values.intervals;
  if(gridChanged){Object.assign(zone,values);zonePersist();
    const row=$('zoneRows').querySelectorAll('.zone-row')[zoneActiveIndex];
    if(row)for(const [key,value] of [['lower',zone.lower],['upper',zone.upper],['intervals',zone.intervals]]){
      const input=row.querySelector(`input[data-key="${key}"]`);if(input&&document.activeElement!==input)input.value=value;
    }
  }
  zoneFormSignature=nextSignature;zoneRevision++;zoneResult=null;$('zoneResults').classList.add('hidden');zoneRenderSummary();
  if(gridChanged)drawPrice();zoneSchedule();
}
function zoneGridShapes(layout){
  if(!zoneActive||!zoneItems.length)return false;
  const mode=$('mode').value;if(!['arithmetic','geometric'].includes(mode))return true;
  for(const zone of zoneItems)for(let i=0;i<=zone.intervals;i++){
    const price=mode==='arithmetic'?zone.lower+(zone.upper-zone.lower)*i/zone.intervals:
      zone.lower*(zone.upper/zone.lower)**(i/zone.intervals);
    layout.shapes.push({type:'line',xref:'x',x0:iso(zone.start),x1:iso(zone.end),yref:'y',y0:price,y1:price,
      line:{color:i===0||i===zone.intervals?'rgba(166,106,227,.72)':'rgba(166,106,227,.42)',width:i===0||i===zone.intervals?1.2:.7,dash:'dash'},layer:'below'});
  }
  return true;
}
function zoneDrawState(value){if(value)cancelTradingDrawing();if(value&&priceTV?.measuring)setTradingMeasure(false);zoneDrawing=value;const button=$('zoneDraw');button.classList.toggle('active',value);button.setAttribute('aria-pressed',String(value));button.textContent=value?'▣ Рисуйте на графике':'▭ Зона';const node=$('priceChart');if(node?._fullLayout)Plotly.relayout(node,{dragmode:value?'drawrect':'pan'});if(typeof updateTradingZones==='function')updateTradingZones();}
function zoneProfileChanged(){
  clearTimeout(zoneTimer);zoneRevision++;zoneResult=null;
  try{const saved=JSON.parse(localStorage.getItem('spotgrid-zones-'+zoneKey())||'[]');
    zoneItems=Array.isArray(saved)?saved.filter(z=>Number.isFinite(z.start+z.end+z.lower+z.upper+z.intervals)&&z.end>z.start&&z.upper>z.lower).slice(0,24):[];
  }catch{zoneItems=[];}
  zoneActive=zoneItems.length>0;zoneActiveIndex=Math.max(0,Math.min(zoneItems.length-1,Number(localStorage.getItem('spotgrid-zone-active-'+zoneKey()))||0));
  zoneDrawState(false);$('zoneResults').classList.add('hidden');zoneRenderRows();
  if(!zoneActive&&typeof metrics==='function')metrics();
  const savedId=localStorage.getItem('spotgrid-zones-last-'+zoneKey());
  const revision=zoneRevision;
  if(savedId)zoneLoadResult(savedId,true,revision).catch(()=>{});
}
function zoneShape(zone,index){
  return {type:'rect',name:`spotgrid-zone-${index}`,xref:'x',yref:'y',x0:iso(zone.start),x1:iso(zone.end),
    y0:zone.lower,y1:zone.upper,fillcolor:'rgba(150,74,213,.14)',opacity:1,
    line:{color:'#a66ae3',width:2},editable:true,layer:'above',
    label:{text:`Зона ${index+1} · ${priceNum(zone.lower)}–${priceNum(zone.upper)}`,
      textposition:'top left',font:{color:'#ddb4ff',size:11}}};
}
function zoneDecoratePrice(layout){
  if(!zoneActive)return;
  zoneIgnoreRelayout=true;
  if(zoneDrawing){layout.dragmode='drawrect';layout.newshape={fillcolor:'rgba(150,74,213,.14)',opacity:1,
    line:{color:'#a66ae3',width:2},editable:true};}
  zoneItems.forEach((zone,index)=>{
    layout.shapes.push(zoneShape(zone,index));
    layout.annotations.push({xref:'x',yref:'y',x:iso(zone.start),y:zone.lower,
      text:`${zoneLabel(zone.start)} · ↓ ${priceNum(zone.lower)}`,showarrow:false,
      xanchor:'left',yanchor:'top',font:{size:10,color:'#ddb4ff'},bgcolor:'rgba(25,28,37,.88)',borderpad:3});
    layout.annotations.push({xref:'x',yref:'y',x:iso(zone.end),y:zone.upper,
      text:`${zoneLabel(zone.end)} · ↑ ${priceNum(zone.upper)}`,showarrow:false,
      xanchor:'right',yanchor:'bottom',font:{size:10,color:'#ddb4ff'},bgcolor:'rgba(25,28,37,.88)',borderpad:3});
  });
}
function zonePriceTraces(traces){
  if(!zoneActive||!zoneResult||!$('showTrades').checked)return;
  const policy=zoneResult.policies[$('zonePolicy').value];if(!policy)return;
  for(const side of ['BUY','SELL']){
    const rows=policy.trades.filter(t=>t.side===side);
    if(!rows.length)continue;
    traces.push({type:'scatter',mode:'markers',x:rows.map(t=>iso(t.t)),y:rows.map(t=>t.price),
      marker:{symbol:side==='BUY'?'triangle-up':'triangle-down',size:8,color:side==='BUY'?'#50e0bb':'#ff7790',line:{color:'#111820',width:1}},
      customdata:rows.map(t=>[t.zone,t.kind,t.quantity,t.fee_quote]),
      hovertemplate:`Зона %{customdata[0]} · ${side==='BUY'?'покупка':'продажа'}<br>Цена %{y}<br>Количество %{customdata[2]}<br>Комиссия %{customdata[3]}<br>%{customdata[1]}<extra></extra>`,name:'Зоны '+side});
  }
}
function zoneReadShape(shape){
  const view=chartView(),step=zoneSeconds(),bounds=chartBounds(view);
  if(!view||!bounds)return null;
  const t0=plotTimestamp(shape.x0),t1=plotTimestamp(shape.x1),y0=Number(shape.y0),y1=Number(shape.y1);
  if(![t0,t1,y0,y1].every(Number.isFinite))return null;
  const start=Math.max(Number(view.start??view.window_start),Math.floor(Math.min(t0,t1)/step)*step);
  const end=Math.min(Number(view.end??view.window_end),Math.ceil(Math.max(t0,t1)/step)*step);
  const lower=Math.min(y0,y1),upper=Math.max(y0,y1);
  if(end<=start||lower<=0||upper<=lower)return null;
  return {start,end,lower,upper,intervals:Number($('grids').value)||10};
}
function zoneOnPricePlot(node){
  node.on('plotly_relayout',event=>{
    if(zoneIgnoreRelayout)return;
    if(!Object.keys(event).some(key=>key.startsWith('shapes')))return;
    const shapes=(node.layout?.shapes||[]).filter(shape=>shape.type==='rect'&&shape.xref==='x'&&shape.yref==='y');
    if(!shapes.length)return;
    let changed=false;
    for(const shape of shapes){
      const parsed=zoneReadShape(shape);if(!parsed)continue;
      const match=/^spotgrid-zone-(\d+)$/.exec(shape.name||'');
      if(match){const index=Number(match[1]);if(zoneItems[index]&&JSON.stringify(zoneItems[index])!==JSON.stringify({...parsed,intervals:zoneItems[index].intervals})){
        zoneItems[index]={...parsed,intervals:zoneItems[index].intervals};zoneActiveIndex=index;changed=true;}}
      else if(zoneItems.length<24){zoneItems.push(parsed);zoneActiveIndex=zoneItems.length-1;changed=true;}
    }
    if(changed){zoneIgnoreRelayout=true;zoneActive=true;zonePersist();zoneRevision++;zoneResult=null;$('zoneResults').classList.add('hidden');
      zoneSyncActiveToForm();zoneRenderRows();zoneDrawState(false);drawPrice();zoneSchedule();}
  });
  zoneIgnoreRelayout=false;
}
function zoneRenderRows(){
  const node=$('zoneRows');
  if(!zoneItems.length){node.innerHTML='';zoneActive=false;zoneMessage('Зоны ещё не заданы. Нарисуйте прямоугольник на графике.');return;}
  if(zoneActive){zoneSyncActiveToForm();zoneRenderSummary();}
  zoneMessage(`${zoneItems.length} зон · время UTC; правая граница не включена в торговлю. Пересечения зон не допускаются.`);
  node.innerHTML=zoneItems.map((z,i)=>`<div class="zone-row ${i===zoneActiveIndex&&zoneActive?'active':''}"><strong>Зона ${i+1}</strong>
    <label>Начало UTC <input data-zone="${i}" data-key="start" type="datetime-local" step="1" value="${zoneDate(z.start)}"></label>
    <label>Конец UTC <input data-zone="${i}" data-key="end" type="datetime-local" step="1" value="${zoneDate(z.end)}"></label>
    <label>Нижняя цена <input data-zone="${i}" data-key="lower" type="number" min="0" step="any" value="${z.lower}"></label>
    <label>Верхняя цена <input data-zone="${i}" data-key="upper" type="number" min="0" step="any" value="${z.upper}"></label>
    <label>Сеток <input data-zone="${i}" data-key="intervals" type="number" min="2" max="${state.profile.venue==='bybit'?200:500}" step="1" value="${z.intervals}"></label>
    <button type="button" class="small-button ${i===zoneActiveIndex&&zoneActive?'active':''}" data-zone-activate="${i}" aria-pressed="${i===zoneActiveIndex&&zoneActive}">В поля</button>
    <button type="button" class="small-button" data-zone-delete="${i}" aria-label="Удалить зону ${i+1}">Удалить</button></div>`).join('');
  node.querySelectorAll('input[data-zone]').forEach(input=>{
    const commit=()=>{
    const index=Number(input.dataset.zone),key=input.dataset.key;
    zoneActive=true;zoneActiveIndex=index;
    const value=key==='start'||key==='end'?Date.parse(input.value+'Z')/1000:Number(input.value);
    if(!Number.isFinite(value)){zoneMessage('Введите корректное значение границы.',true);return;}
    if(zoneItems[index][key]===value)return;
    zoneItems[index][key]=value;zonePersist();zoneRevision++;zoneResult=null;zoneSyncActiveToForm();zoneRenderSummary();
    $('zoneResults').classList.add('hidden');drawPrice();zoneSchedule();
    };
    input.oninput=commit;input.onchange=commit;
  });
  node.querySelectorAll('[data-zone-activate]').forEach(button=>button.onclick=()=>{
    const index=Number(button.dataset.zoneActivate);zoneActive=true;zoneActiveIndex=index;
    localStorage.setItem('spotgrid-zone-active-'+zoneKey(),String(index));zoneSyncActiveToForm();zoneRenderRows();drawPrice();
  });
  node.querySelectorAll('[data-zone-delete]').forEach(button=>button.onclick=()=>{
    const removed=Number(button.dataset.zoneDelete);zoneItems.splice(removed,1);zonePersist();zoneRevision++;
    zoneResult=null;if(zoneActiveIndex>removed)zoneActiveIndex--;else if(zoneActiveIndex>=zoneItems.length)zoneActiveIndex=Math.max(0,zoneItems.length-1);
    if(!zoneItems.length){zoneActive=false;referenceForm();}
    localStorage.setItem('spotgrid-zone-active-'+zoneKey(),String(zoneActiveIndex));
    $('zoneResults').classList.add('hidden');zoneRenderRows();if(!zoneActive&&typeof metrics==='function')metrics();drawPrice();zoneSchedule();
  });
}
function zoneValidate(){
  if(!zoneItems.length)throw Error('Сначала нарисуйте хотя бы одну зону.');
  const sorted=zoneItems.slice().sort((a,b)=>a.start-b.start);
  const max=state.profile.venue==='bybit'?200:500;
  for(const [index,z] of sorted.entries()){
    if(![z.start,z.end,z.lower,z.upper,z.intervals].every(Number.isFinite)||z.end<=z.start||z.lower<=0||z.upper<=z.lower||
       !Number.isInteger(z.intervals)||z.intervals<2||z.intervals>max)throw Error(`Проверьте границы и число сеток зоны ${index+1}.`);
    if(index&&sorted[index-1].end>z.start)throw Error('Зоны пересекаются по времени: сдвиньте границы.');
  }
  return sorted;
}
function zoneSchedule(){
  clearTimeout(zoneTimer);if(!zoneItems.length)return;
  if(zoneJob&&!zoneCancelRequested){zoneCancelRequested=true;api('/api/research/cancel',{id:zoneJob}).catch(()=>{});}
  zoneTimer=setTimeout(()=>zoneRun().catch(e=>zoneMessage(e.message,true)),1200);
}
async function zoneRun(){
  clearTimeout(zoneTimer);
  const zones=zoneValidate();
  if(zoneJob){zoneMessage('Останавливаю прежний расчёт перед обновлением зон…');return;}
  const settings=getForm();const revision=zoneRevision;
  zoneMessage('Проверяю котировки и рассчитываю оба способа переноса…');
  try{
    const job=await api('/api/research/zones',{settings,zones,start:zones[0].start,end:zones.at(-1).end});
    zoneJob=job.id;zoneCancelRequested=false;$('zoneProgress').classList.remove('hidden');
    zonePoll(revision);
  }catch(e){zoneMessage(e.message,true);throw e;}
}
async function zonePoll(revision){
  clearTimeout(zonePollTimer);if(!zoneJob)return;
  try{
    const job=await api('/api/research/job?id='+encodeURIComponent(zoneJob));
    $('zoneProgressBar').max=job.total||1;$('zoneProgressBar').value=job.done||0;
    zoneMessage(job.message,job.status==='error');
    if(job.status==='running'){zonePollTimer=setTimeout(()=>zonePoll(revision),800);return;}
    zoneJob=null;$('zoneProgress').classList.add('hidden');
    if(revision!==zoneRevision){zoneSchedule();return;}
    if(job.status==='done'){
      await zoneLoadResult(job.id,false,revision);
      if(typeof refreshStudies==='function')refreshStudies();
    }
  }catch(e){zoneMessage(e.message,true);zoneJob=null;$('zoneProgress').classList.add('hidden');}
}
async function zoneLoadResult(id,silent=false,expectedRevision=null){
  const result=await api('/api/research/result?id='+encodeURIComponent(id)+'&interval='+state.interval);
  if(result.kind!=='zones'||result.settings.venue!==state.profile.venue||result.settings.symbol!==state.profile.symbol)return;
  if(expectedRevision!==null&&expectedRevision!==zoneRevision)return;
  zoneResult=result;zoneItems=result.zones.map(z=>({...z}));zoneActive=true;zoneActiveIndex=0;
  localStorage.setItem('spotgrid-zone-active-'+zoneKey(),'0');zonePersist();zoneRenderRows();zoneDrawState(false);
  localStorage.setItem('spotgrid-zones-last-'+zoneKey(),id);
  zoneRenderResult();zoneRenderSummary();drawPrice();if(!silent)zoneMessage('Оба варианта перехода рассчитаны; отчёт и журнал приведены ниже.');
}
function zoneRenderResult(){
  if(!zoneResult)return;
  const result=zoneResult,quote=quoteAsset();$('zoneResults').classList.remove('hidden');
  const m1=result.policies.liquidate.metrics,m2=result.policies.carry.metrics;
  const rows=[['Начальный капитал','initial_equity'],['Конечный капитал','final_equity'],
    ['Общий PnL','total_pnl'],['Доходность, %','return_pct'],['Все комиссии','fees_quote'],
    ['Издержки переходов¹','transition_cost_quote'],['Исполнения','fills'],['Просадка по закрытиям, %','max_close_drawdown_pct']];
  $('zoneComparison').innerHTML=`<div class="zone-table-scroll"><table><thead><tr><th>Показатель</th><th>Продать base</th><th>Перенести base и quote</th></tr></thead><tbody>${rows.map(([label,key])=>
    `<tr><td>${label}</td><td>${num(m1[key],key==='fills'?0:quoteDigits())}</td><td>${num(m2[key],key==='fills'?0:quoteDigits())}</td></tr>`).join('')}</tbody></table></div>`;
  const stageRows=[];
  for(const [policy,label] of [['liquidate','Продажа base'],['carry','Перенос активов']]){
    for(const stage of result.policies[policy].stages){const b=stage.bounds;
      stageRows.push(`<tr><td>${label}</td><td>${stage.zone}</td><td>${esc(zoneLabel(b.start))} — ${esc(zoneLabel(b.end))}</td><td>${priceNum(b.lower)}–${priceNum(b.upper)} · ${b.intervals}</td><td>${money(stage.opening_equity)}</td><td>${money(stage.gap_pnl)}</td><td>${money(stage.pnl)}</td><td>${money(stage.fees_quote)}</td><td>${money(stage.transition_cost_quote)}</td><td>${money(stage.final_equity)}</td><td>${num(stage.base,8)}</td></tr>`);
    }
  }
  $('zoneStages').innerHTML=`<h4>Этапы и передача капитала</h4><div class="zone-table-scroll"><table><thead><tr><th>Переход</th><th>Зона</th><th>Время UTC</th><th>Диапазон · сетки</th><th>На входе</th><th>Разрыв</th><th>PnL этапа</th><th>Комиссии</th><th>Переход¹</th><th>На выходе</th><th>Остаток base</th></tr></thead><tbody>${stageRows.join('')}</tbody></table></div>`;
  const policy=result.policies[$('zonePolicy').value],trades=policy.trades;
  $('zoneTrades').innerHTML=`<div class="zone-table-scroll"><table><thead><tr><th>Зона</th><th>Время UTC</th><th>Сторона</th><th>Причина</th><th>Количество</th><th>Цена</th><th>Комиссия</th></tr></thead><tbody>${trades.slice(0,200).map(t=>
    `<tr><td>${t.zone}</td><td>${utc(t.t)}</td><td>${t.side}</td><td>${esc(t.kind)}</td><td>${num(t.quantity,8)}</td><td>${priceNum(t.price)}</td><td>${num(t.fee_quote,8)} ${esc(quote)}</td></tr>`).join('')}</tbody></table></div><p class="tiny muted">Показано ${Math.min(200,trades.length)} из ${policy.trades_total}. Полный журнал двух режимов — в CSV.</p>`;
  $('zoneReportNote').textContent=`¹ Издержки переходов включены в комиссии и PnL: taker-комиссия + проскальзывание относительно рыночной цены. Не прибавляйте их второй раз. ${result.warnings.join(' ')}`;
  $('zoneExports').innerHTML=`<a href="/api/research/export?id=${encodeURIComponent(result.id)}&format=csv" download>Скачать общий журнал CSV</a><a href="/api/research/export?id=${encodeURIComponent(result.id)}&format=json" download>Скачать полный отчёт JSON</a>`;
  const initial=result.policies.liquidate.metrics.initial_equity;
  const colors={profit:'#16c784',loss:'#ea3943'};
  const styles={liquidate:'solid',carry:'dash'};
  const labels={liquidate:'Продажа base',carry:'Перенос активов'};
  const curves=[];
  for(const [name,data] of Object.entries(result.policies)){
    const x=data.equity.map(p=>iso(p.t)),pnl=data.equity.map(p=>p.value-initial);
    for(const side of ['profit','loss']){
      const positive=side==='profit';
      curves.push({type:'scatter',mode:'lines',x,
        y:pnl.map(v=>positive?(v>=0?v:null):(v<=0?v:null)),connectgaps:false,
        name:labels[name],legendgroup:name,showlegend:side==='profit',
        line:{width:2,color:colors[side],dash:styles[name]},
        fill:'tozeroy',fillcolor:positive?'rgba(22,199,132,0.12)':'rgba(234,57,67,0.12)',
        hovertemplate:`%{x|%d %b %H:%M}<br>PnL: %{y:.2f} ${quote}<extra>${labels[name]}</extra>`});
    }
  }
  Plotly.react('zoneEquityChart',curves,{...baseLayout(),showlegend:true,hovermode:'x unified',
    legend:{orientation:'h',font:{color:css('--muted')}},margin:{l:58,r:20,t:22,b:40},
    xaxis:{type:'date',gridcolor:css('--line')},
    yaxis:{title:`PnL · ${quote}`,gridcolor:css('--line'),zeroline:true,zerolinecolor:css('--muted'),zerolinewidth:1}},plotConfig);
}
document.addEventListener('DOMContentLoaded',()=>{
  ['lower','upper','grids','investment','mode','fee','takerFee','marketSlippage','quoteReserve','baseReserve',
   'executionPath','finishMode','triggerEnabled','triggerPrice','tpsl','takeProfit','stopLoss','sellOnStop'].forEach(id=>{
    $(id).addEventListener('input',zoneFormParametersChanged);$(id).addEventListener('change',zoneFormParametersChanged);
  });
  $('zoneDraw').onclick=()=>{if(!chartView()?.candles?.length){zoneMessage('Сначала загрузите котировки на график.',true);return;}
    zoneActive=true;zoneSyncActiveToForm();drawPrice();zoneDrawState(!zoneDrawing);};
  $('zoneCalculate').onclick=()=>zoneRun().catch(e=>zoneMessage(e.message,true));
  $('zoneCancel').onclick=()=>{if(zoneJob)api('/api/research/cancel',{id:zoneJob}).catch(e=>zoneMessage(e.message,true));};
  $('zonePolicy').onchange=()=>{zoneRenderResult();if(zoneActive)zoneRenderSummary();if(chartView())drawPrice();};
  $('zoneSaveReport').onclick=async()=>{
    if(!zoneResult)return;
    $('zoneSaveReport').disabled=true;$('zoneReportLink').textContent='Создание страницы…';
    try{const job=await api('/api/reports/create',{source_id:zoneResult.id,title:'Цепочка зон · '+state.profile.symbol});
      for(;;){await new Promise(resolve=>setTimeout(resolve,700));const status=await api('/api/research/job?id='+job.id);
        if(status.status==='running')continue;
        if(status.status!=='done')throw Error(status.message);
        const link=document.createElement('a');link.href=status.report_url;link.target='_blank';link.rel='noopener';
        link.textContent='Открыть сохранённый отчёт ↗';$('zoneReportLink').replaceChildren(link);break;}
    }catch(e){zoneMessage(e.message,true);$('zoneReportLink').textContent='';}
    finally{$('zoneSaveReport').disabled=false;}
  };
});

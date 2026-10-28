'use strict';
let activeStudy=null,studyTimer=null,optimizationResult=null,optimizationPage=0;
let optimizationDirection=-1,researchSignature=null,studyViewSequence=0,optimizationRenderSequence=0;
let appliedTestPeriod=null;
const OPTIONAL_PRICE_AXES=[
  ['trigger_price','Trigger','optimizeTrigger','optTriggerFields','optTriggerIncludeDisabled'],
  ['take_profit','TakeProfit','optimizeTakeProfit','optTakeProfitFields','optTakeProfitIncludeDisabled'],
  ['stop_loss','StopLoss','optimizeStopLoss','optStopLossFields','optStopLossIncludeDisabled']
];
const MAX_SEARCH_SPACE=500000;

function getForm(){
  return {...getBaseForm(),base_asset:state.profile.base_asset,quote_asset:state.profile.quote_asset,taker_fee_pct:Number($('takerFee').value),
    slippage_bps:Number($('marketSlippage').value),reserve_pct:Number($('quoteReserve').value),
    base_reserve_orders:Number($('baseReserve').value),path:$('executionPath').value,end_mode:$('finishMode').value};
}
function signature(){try{return JSON.stringify({settings:getForm(),start:$('testStart').value,end:$('testEnd').value});}catch{return '!invalid';}}
function commitTestPeriod(){const start=$('testStart').value,end=$('testEnd').value;if(!start||!end||end<=start){$('testPeriodError').textContent='Укажите корректный диапазон: дата начала должна быть раньше даты окончания.';return false;}appliedTestPeriod={start,end};$('testPeriodError').textContent='';markResearchStale();return true;}
function setModeButtons(){
  $('historyMode').classList.toggle('active',state.mode==='history');
  $('calculationDetails').classList.toggle('hidden',state.mode!=='simulation');
  $('simulationMode').classList.toggle('active',state.mode==='simulation');
  $('tradeLabel').textContent=state.mode==='simulation'?'Сделки модели':'Покупки / продажи';
  $('orderTimeHeader').textContent=state.mode==='simulation'?'Свеча, UTC':'Время, UTC';
  $('ordersDescription').textContent=state.mode==='simulation'?
    'Смоделированные исполнения. Время — начало исходной свечи; этап пути указан в подсказке.':
    'Записи выбранной стратегии в заданном диапазоне времени.';
}
function markResearchStale(){
  const stale=state.mode==='simulation'&&state.computed&&signature()!==researchSignature;
  $('researchState').classList.toggle('stale',!!stale);
  if(stale){$('researchState').textContent='Параметры или даты изменены. На графике предыдущий результат; нажмите «Рассчитать».';return;}
  if(state.mode==='simulation'&&state.calculation){
    const r=state.calculation,m=r.metrics;
    $('researchState').textContent=`OHLC-модель · ${utc(r.start)} — ${utc(r.end)} · ${num(m.cycles,0)} циклов · Buy & Hold ${num(m.buy_hold_return_pct)}% · биржевая идентичность не подтверждена`;
  }else $('researchState').textContent='История вашего бота. Для проверки новых параметров нажмите «Рассчитать».';
}
function researchProfileChanged(){
  studyViewSequence++;researchSignature=null;state.calculation=null;
  $('takerFee').value=state.profile.fee_pct;$('marketSlippage').value=0;
  $('quoteReserve').value=state.profile.venue==='binance'?1:0;
  $('baseReserve').value=state.profile.venue==='binance'?1:0;
  $('baseReserve').disabled=state.profile.venue==='bybit';
  $('calculatedQuantity').textContent='';setModeButtons();markResearchStale();if(typeof updatePairUnits==='function')updatePairUnits();
  const p=state.profile;
  for(const [prefix,value] of [['Lower',Number(p.lower)],['Upper',Number(p.upper)]]){
    $('opt'+prefix+'Min').value=(value*.98).toFixed(2);
    $('opt'+prefix+'Max').value=(value*1.02).toFixed(2);
    $('opt'+prefix+'Step').value=(value*.02).toFixed(2);
  }
  const delta=p.intervals>=30?10:5;
  $('optGridsMin').value=Math.max(2,p.intervals-delta);$('optGridsMax').value=p.intervals+delta;$('optGridsStep').value=delta;
  countCombinations();
  refreshStudies();
}
function ranges(){
  const result={};
  for(const [name,prefix] of [['lower','Lower'],['upper','Upper'],['intervals','Grids']]){
    result[name]={min:$('opt'+prefix+'Min').value,max:$('opt'+prefix+'Max').value,step:$('opt'+prefix+'Step').value};
  }
  for(const [key,prefix,enabled,fields,disabled] of OPTIONAL_PRICE_AXES){
    if(!$(enabled).checked)continue;
    result[key]={min:$('opt'+prefix+'Min').value,max:$('opt'+prefix+'Max').value,step:$('opt'+prefix+'Step').value,
      include_disabled:$(disabled).checked};
  }
  if($('optimizeSellOnStop').checked)result.sell_all_on_stop=true;
  return result;
}
function countCombinations(){
  let count=1,invalid=false;
  const axisSize=(spec,includeDisabled=false)=>{
    const lo=Number(spec.min),hi=Number(spec.max),step=Number(spec.step);
    if(!Number.isFinite(lo+hi+step)||step<=0||hi<lo)return NaN;
    return Math.floor((hi-lo)/step+1e-9)+1+(includeDisabled?1:0);
  };
  const selected=ranges();
  for(const key of ['lower','upper','intervals']){
    const size=axisSize(selected[key]);if(!Number.isFinite(size)){invalid=true;break;}
    count=Math.min(MAX_SEARCH_SPACE+1,count*size);
  }
  if(!invalid)for(const [key] of OPTIONAL_PRICE_AXES){
    if(!selected[key])continue;
    const size=axisSize(selected[key],selected[key].include_disabled);if(!Number.isFinite(size)){invalid=true;break;}
    count=Math.min(MAX_SEARCH_SPACE+1,count*size);
  }
  if(!invalid&&selected.sell_all_on_stop)count=Math.min(MAX_SEARCH_SPACE+1,count*2);
  if(invalid)count=NaN;
  $('combinationCount').textContent=Number.isFinite(count)?(count>MAX_SEARCH_SPACE?'> 500 000 комбинаций':`${num(count,0)} комбинаций`):'Проверьте диапазоны';
  $('combinationCount').classList.toggle('negative',!Number.isFinite(count)||count>MAX_SEARCH_SPACE);
  if($('searchPlan')){
    const budget=Math.min(Number($('searchTrials').value),count),full=$('searchMethod').value==='full',genetic=$('searchMethod').value==='genetic';
    $('geneticControls').classList.toggle('hidden',!genetic);
    $('searchPlan').textContent=full?
      `Перебор комбинаций: до ${num(budget,0)} новых вариантов за запуск. Чтобы проверить все ${num(count,0)}, продолжайте поиск после остановки. Время ограничено выбранным бюджетом.`:
      genetic?`Генетический поиск: до ${num(budget,0)} новых оценок, популяция ${$('geneticPopulation').value}, мутация гена ${$('geneticMutation').value}%. Отбор по выбранному критерию, скрещивание и мутации только в пределах заданных от / до / шаг. Проверенные особи не пересчитываются; глобальный максимум не гарантируется.`+
        (budget<Number($('geneticPopulation').value)*2?' Небольшой бюджет: для нескольких поколений увеличьте число оценок хотя бы до двух размеров популяции.':''):
        `До ${num(budget,0)} новых вариантов: 60% — охват диапазона, 40% — уточнение соседей лидеров. Все расчёты на исходных свечах и полном обучающем отрезке; глобальный максимум не гарантируется.`;
  }
  return count;
}
function searchOptions(){
  const options={method:$('searchMethod').value,max_trials:Number($('searchTrials').value),time_limit_seconds:Number($('searchTime').value),seed:Number($('searchSeed').value),workers:Number($('computeWorkers').value),use_local:$('computeLocal').checked,use_remote:$('computeRemote').checked};
  if(options.method==='genetic'){options.population_size=Number($('geneticPopulation').value);options.mutation_rate=Number($('geneticMutation').value)/100;}
  return options;
}
function duration(seconds){if(!Number.isFinite(seconds))return '—';return seconds<60?`${Math.ceil(seconds)} с`:seconds<3600?`${num(seconds/60,1)} мин`:`${num(seconds/3600,1)} ч`;}
function researchPayload(){
  const settings=getForm();
  if(settings.mode==='unknown')throw Error('Выберите режим сетки для расчёта. На скриншоте Bybit он не подтверждён.');
  if(settings.trailing_up)throw Error('Trailing Up пока не моделируется: отключите его, чтобы не подменять динамическую стратегию статичной сеткой.');
  if(!Number.isFinite(settings.fee_pct+settings.taker_fee_pct+settings.slippage_bps))throw Error('Проверьте комиссии и проскальзывание.');
  if($('triggerEnabled').checked&&!(Number(settings.trigger_price)>0)&&!$('optimizeTrigger').checked)throw Error('Укажите положительную цену активации.');
  if($('tpsl').checked&&!settings.take_profit&&!settings.stop_loss&&!$('optimizeTakeProfit').checked&&!$('optimizeStopLoss').checked)throw Error('Укажите Take Profit или Stop Loss.');
  if(!$('testStart').value||!$('testEnd').value||$('testEnd').value<=$('testStart').value)throw Error('Укажите начало и конец периода тестирования.');
  if(!appliedTestPeriod||appliedTestPeriod.start!==$('testStart').value||appliedTestPeriod.end!==$('testEnd').value)throw Error('Нажмите «Применить», чтобы установить период тестирования.');
  return {settings,start:appliedTestPeriod.start,end:appliedTestPeriod.end};
}
function restoreOptionalRanges(searchRanges={}){
  for(const [key,prefix,enabled,fields,disabled] of OPTIONAL_PRICE_AXES){
    const spec=searchRanges[key];$(enabled).checked=!!spec;
    $(fields).classList.toggle('hidden',!spec);
    if(spec){
      for(const [part,suffix] of [['min','Min'],['max','Max'],['step','Step']])$('opt'+prefix+suffix).value=spec[part];
      $(disabled).checked=spec.include_disabled!==false;
    }
  }
  $('optimizeSellOnStop').checked=searchRanges.sell_all_on_stop===true;
}
function formatCandidateOptions(parameters){
  const labels={trigger_price:'Активация',take_profit:'TP',stop_loss:'SL',sell_all_on_stop:'Продажа base при остановке'};
  return Object.keys(labels).filter(key=>Object.prototype.hasOwnProperty.call(parameters,key)).map(key=>{
    const value=parameters[key];
    return `${labels[key]}: ${value===null?'выкл':typeof value==='boolean'?(value?'да':'нет'):num(value,quoteDigits(state.profile?.quote_asset||'USDT')===8?8:4)}`;
  }).join(' · ')||'—';
}
function busyStudy(id){
  activeStudy=id;
  $('researchProgress').classList.toggle('hidden',!id);
  $('calculate').disabled=!!id;$('startOptimization').disabled=!!id;
  $('openBest').disabled=!!id||!optimizationResult?.best_id;
  $('continueSearch').disabled=!!id;
  if($('createReport'))$('createReport').disabled=!!id;
  if($('reportBest'))$('reportBest').disabled=!!id||!optimizationResult?.best_id;
  $('cancelStudy').textContent='Остановить';
}
async function startStudy(kind,payload){
  try{
    $('formError').textContent='';error('');tab('optimization');
    const data=await api('/api/research/'+(kind==='optimization'?'optimize':'simulate'),payload||researchPayload());
    busyStudy(data.id);$('studyStatus').textContent=data.message;pollStudy();refreshStudies();
  }catch(e){$('formError').textContent=e.message;error(e.message);}
}
function showOptimization(result){
  $('formError').textContent='';
  optimizationResult=result;optimizationPage=0;
  const profile=state.profiles.find(p=>p.venue===result.settings.venue&&p.symbol===result.settings.symbol);
  const config={...result.settings,base_asset:result.settings.base_asset||profile?.base_asset,
    quote_asset:result.settings.quote_asset||profile?.quote_asset};
  state.mode='history';state.computed=null;state.resultId=null;state.calculation=null;
  applyRunControls({config,start:result.manifest.start,end:result.manifest.end});
  for(const [key,prefix] of [['lower','Lower'],['upper','Upper'],['intervals','Grids']]){
    const range=result.ranges[key];
    for(const [part,suffix] of [['min','Min'],['max','Max'],['step','Step']])$('opt'+prefix+suffix).value=range[part];
  }
  restoreOptionalRanges(result.ranges||{});
  $('rankMetric').value=result.rank_by;$('holdoutPart').value=String(result.holdout_pct);
  if(result.search){
    $('searchMethod').value=result.search.method;$('searchTrials').value=result.search.max_trials;
    const limit=String(result.search.time_limit_seconds);
    if(!Array.from($('searchTime').options).some(option=>option.value===limit))$('searchTime').add(new Option(duration(result.search.time_limit_seconds),limit));
    $('searchTime').value=limit;$('searchSeed').value=result.search.seed;
    if(typeof restoreComputeControls==='function')restoreComputeControls(result.search);
    if(result.search.method==='genetic'){
      $('geneticPopulation').value=result.search.population_size;$('geneticMutation').value=result.search.mutation_rate*100;
    }
  }
  $('savedResearch').value=result.id;countCombinations();
  setModeButtons();metrics();markResearchStale();loadView();
  $('resultSort').value=result.rank_by;optimizationDirection=['max_drawdown_pct','fees_quote'].includes(result.rank_by)?1:-1;
  renderOptimization();tab('optimization');
}
async function pollStudy(){
  clearTimeout(studyTimer);if(!activeStudy)return;
  try{
    const job=await api('/api/research/job?id='+encodeURIComponent(activeStudy));
    $('studyStatus').textContent=job.message;$('studyProgress').max=job.total||1;$('studyProgress').value=job.done||0;
    if(job.search){
      const s=job.search,stage={global:'Обзор диапазона',local:'Уточнение лидеров',global_fill:'Дополнительный обзор',full:'Полный перебор',genetic:'Генетический поиск',holdout:'Проверка лидера на отдельном отрезке'}[s.stage]||'Поиск';
      $('studyStatus').textContent=`${stage} · новых ${num(job.done,0)} / ${num(job.total,0)} · всего ${num(s.evaluated||0,0)} / ${num(s.space_count||0,0)}`+
        (s.capacity?` · агентов ${s.capacity} · в пакете ${s.running||0} · ${num(s.passes_per_minute||0,1)} прох./мин`:'')+
        (s.generation!==null&&s.generation!==undefined?` · поколение ${s.generation+1}`:'')+
        (s.new_done>=8?` · осталось ≈${duration(s.estimated_remaining_seconds)} · весь диапазон ≈${duration(s.estimated_full_seconds)} (оценка)`:' · измерение скорости…');
    }
    if(job.status==='running'){studyTimer=setTimeout(pollStudy,700);return;}
    busyStudy(null);await refreshStudies();
    if(job.status==='done'){
      if(job.kind==='report'){
        const link=document.createElement('a');link.href=job.report_url;link.target='_blank';link.rel='noopener';
        link.textContent='Открыть сохранённый отчёт ↗';$('reportReady').replaceChildren(link);$('reportReady').classList.remove('hidden');
      }else if(job.kind==='simulation')await loadComputed(job.id,true);
      else showOptimization(await api('/api/research/result?id='+job.id+'&compact=1'));
      toast(job.message+'. Результат сохранён.');
    }else if(job.status==='cancelled'){
      $('formError').textContent='';toast('Остановлено. Завершённого результата в этом запуске нет.');
    }else {error(job.message);$('formError').textContent=job.message;}
  }catch(e){busyStudy(null);error(e.message);}
}
function applyRunControls(result){
  const c=result.config;
  const profile=state.profiles.find(p=>p.venue===c.venue&&p.symbol===c.symbol);
  if(!profile)throw Error('Для результата нет доступного профиля пары');
  if(state.profile.id!==profile.id){
    $('strategy').innerHTML=state.profiles.filter(p=>p.venue===profile.venue).map(p=>`<option value="${p.id}">${esc(pairLabel(p))}</option>`).join('');
    setProfile(profile.id);
  }
  for(const [id,key] of [['lower','lower'],['upper','upper'],['grids','intervals'],['investment','investment'],['fee','fee_pct'],
    ['takerFee','taker_fee_pct'],['marketSlippage','slippage_bps'],['quoteReserve','reserve_pct'],['baseReserve','base_reserve_orders'],
    ['mode','mode'],['executionPath','path'],['finishMode','end_mode']])$(id).value=c[key];
  $('trailing').checked=false;$('triggerEnabled').checked=c.trigger_price!==null;$('triggerPrice').value=c.trigger_price||'';
  $('tpsl').checked=c.take_profit!==null||c.stop_loss!==null;$('takeProfit').value=c.take_profit||'';$('stopLoss').value=c.stop_loss||'';
  $('sellOnStop').checked=c.sell_all_on_stop;toggleConditions();formHints();
  $('testStart').value=iso(result.start).slice(0,10);$('testEnd').value=iso(result.end).slice(0,10);
  appliedTestPeriod={start:$('testStart').value,end:$('testEnd').value};$('testPeriodError').textContent='';
}
async function loadComputed(id,apply=true,windowRange=null){
  if(apply){if(state.chartDetailTimer!==null){clearTimeout(state.chartDetailTimer);state.chartDetailTimer=null;}state.chartRange=null;state.chartYRange=null;}
  const sequence=++studyViewSequence;
  $('chartLoading').classList.remove('hidden');
  try{
    const query=new URLSearchParams({id,interval:state.interval,compact:'1'});
    if(windowRange){query.set('window_start',String(windowRange.start));query.set('window_end',String(windowRange.end));}
    const result=await api('/api/research/result?'+query);
    if(sequence!==studyViewSequence)return;
    if(result.kind!=='simulation'){
      if(apply&&typeof zoneDeactivate==='function')zoneDeactivate();
      showOptimization(result);return;
    }
    const metadata=state.profiles.find(p=>p.venue===result.config.venue&&p.symbol===result.config.symbol);
    result.config.base_asset??=metadata?.base_asset;result.config.quote_asset??=metadata?.quote_asset;
    if(apply)applyRunControls(result);
    else if(state.resultId!==id)return;
    if((apply||state.mode!=='simulation')&&typeof zoneDeactivate==='function')zoneDeactivate();
    state.viewSeq++;state.mode='simulation';state.resultId=id;state.calculation=result;
    state.computed={...result.chart,metrics:result.metrics,id};
    $('savedResearch').value=id;
    if(apply)researchSignature=signature();
    setModeButtons();renderSimMetrics();drawPrice();renderOrders();markResearchStale();
    const last=result.chart.candles.at(-1);
    $('marketPrice').textContent=last?priceNum(last.close):'—';$('priceDate').textContent=last?utc(last.t+last.seconds)+' UTC':'';
    $('quoteSource').textContent=result.manifest.venue.toUpperCase()+' Spot · симуляция';
    $('equityNote').textContent=result.chart.equity_note+' · '+result.warnings.join(' ');
    $('coverageNote').textContent=`Исследовано ${num(result.manifest.bars,0)} исходных свечей, шаг ${result.base_seconds} с. На графике ${num(result.chart.candles.length,0)} свечей.`+
      (result.chart.aggregated?` Обзор ${displayPeriod(result.chart.display_seconds)}, выбран интервал ${displayPeriod(result.chart.requested_seconds)}. При увеличении до диапазона не более 7 000 свечей загрузятся точные свечи выбранного интервала.`:'');
    $('calculatedQuantity').textContent='Покупка в модели: '+num(result.metrics.quantity_per_buy,8)+' '+result.config.base_asset;
    $('appStatus').textContent='Расчёт сохранён · '+id.slice(0,8);
  }catch(e){error(e.message);}
  finally{if(sequence===studyViewSequence)$('chartLoading').classList.add('hidden');}
}
function renderSimMetrics(){
  const r=state.calculation;if(!r)return;
  $('metricsTitle').textContent='Показатели симуляции';
  const m=r.metrics;
  const items=[['Капитал в модели',m.final_equity,r.config.quote_asset,false],['Общий PnL',m.total_pnl,r.config.quote_asset,true],
    ['Доходность',m.return_pct,'%',true],['Макс. просадка',m.max_drawdown_pct,'%',false],['Комиссии',m.fees_quote,r.config.quote_asset+' экв.',false]];
  $('metrics').innerHTML=items.map(([label,v,unit,col])=>`<div><div class="metric-label">${label}</div><div class="metric-value ${col?(v>=0?'positive':'negative'):''}">${unit==='%'?num(v):money(v,r.config.quote_asset)}</div><div class="metric-sub">${unit}</div></div>`).join('');
  const details=[['Начальный капитал',money(r.config.investment,r.config.quote_asset)+' '+r.config.quote_asset],
    ['Прибыль парных циклов',money(m.grid_profit_model,r.config.quote_asset)+' '+r.config.quote_asset],
    ['Реализованный PnL',money(m.realized_pnl,r.config.quote_asset)+' '+r.config.quote_asset],
    ['Нереализованный PnL',money(m.unrealized_pnl,r.config.quote_asset)+' '+r.config.quote_asset],
    ['Исполнений',num(m.fills,0)],['Циклов buy → sell',num(m.cycles,0)],
    ['Остаток quote',money(m.cash,r.config.quote_asset)+' '+r.config.quote_asset],['Остаток base',num(m.base,8)+' '+r.config.base_asset]];
  $('calculationDetails').innerHTML=details.map(([label,value])=>`<div><span>${label}</span><strong>${esc(value)}</strong></div>`).join('');
  $('snapshotLabel').innerHTML=`<span class="simulation-label">СИМУЛЯЦИЯ</span> · ${iso(r.start).slice(0,10)} — ${iso(r.end).slice(0,10)} · <a href="/api/research/export?id=${r.id}&format=json">JSON</a> · <a href="/api/research/export?id=${r.id}">Сделки CSV</a>`;
}
async function refreshStudies(){
  if(!state.profile)return;
  try{
    const jobs=await api('/api/research/jobs'),selected=$('savedResearch').value;
    $('savedResearch').innerHTML='<option value="">Выберите сохранённый расчёт</option>'+jobs.filter(j=>j.status==='done'&&['simulation','optimization','zones'].includes(j.kind)).map(j=>`<option value="${j.id}" data-kind="${j.kind}">${j.kind==='optimization'?({adaptive:'Обзор',full:'Перебор',genetic:'Генетический'}[j.search_method]||'Перебор'):j.kind==='zones'?'Цепочка зон':'Расчёт'} · ${esc(j.symbol)} · ${j.created_at.slice(0,16).replace('T',' ')} UTC · ${j.id.slice(0,6)}</option>`).join('');
    $('savedResearch').value=selected;
    const running=jobs.find(j=>j.status==='running');
    if(running&&!activeStudy){busyStudy(running.id);pollStudy();}
  }catch{/* An older server can still serve the read-only history view during an update. */}
}
function researchWasDeleted(id){
  if(state.resultId===id){studyViewSequence++;state.mode='history';state.resultId=null;state.computed=null;state.calculation=null;setModeButtons();metrics();loadView();}
  if(optimizationResult?.id===id){optimizationResult=null;$('optimizationResults').classList.add('hidden');}
  if($('savedResearch').value===id)$('savedResearch').value='';
  refreshStudies();
}async function renderOptimization(){
  const r=optimizationResult;if(!r)return;
  const sequence=++optimizationRenderSequence;
  const best=r.best_row||r.rows?.find(x=>x.id===r.best_id),hold=r.holdout_best,quote=r.settings.quote_asset||'USDT';$('optimizationQuote').textContent=quote;
  let text=`${r.settings.venue.toUpperCase()} ${r.settings.symbol} · капитал ${money(r.settings.investment,quote)} ${quote}. Проверено ${r.combinations}; допустимо ${r.valid_count}. Подбор ${iso(r.training_start).slice(0,10)} — ${iso(r.training_end).slice(0,10)} UTC. ${r.note}`;
  if(best)text+=` Лидер по критерию запуска: №${best.id}, PnL ${money(best.metrics.total_pnl,quote)} ${quote}.`;
  if(r.search){
    const s=r.search,reason={time_limit:'лимит времени',trial_limit:'бюджет вариантов',cancelled:'остановлено пользователем',exhausted:'все варианты проверены',interrupted:'восстановлено после прерывания'}[s.stop_reason]||s.stop_reason;
    text+=` ${s.exhaustive?'Полное покрытие':'ЧАСТИЧНЫЙ ПОИСК'}: ${num(s.evaluated,0)} / ${num(s.space_count,0)} (${num(s.coverage_pct,2)}%). ${reason}; время поиска ${duration(s.elapsed_seconds)}. Повторно использовано ${num(s.reused,0)} оценок.`;
    if(!s.exhaustive)text+=' Лидер только среди проверенных вариантов; глобальный максимум не доказан.';
    if(s.execution)text+=` Исполнение: ${s.execution.mode==='serial'?'последовательное':'параллельное'}, агентов ${s.execution.capacity}.`;
    if(s.method==='genetic')text+=` Генетический алгоритм: популяция ${s.population_size}, мутация гена ${num(s.mutation_rate*100,0)}%, поколений ${s.generations}, seed ${s.seed}.`;
  }
  if(r.holdout_skipped)text+=' Проверочный отрезок не рассчитан из-за остановки; доступен только результат подбора.';
  if(hold)text+=hold.error?` Проверка: ${hold.error}`:` Проверочный отрезок ${iso(hold.start).slice(0,10)} — ${iso(hold.end).slice(0,10)} (${num(r.actual_holdout_pct,1)}% свечей): PnL ${money(hold.metrics.total_pnl,quote)} ${quote}; доходность ${num(hold.metrics.return_pct)}%.`;
  $('optimizationNote').textContent=text;$('optimizationResults').classList.remove('hidden');
  $('openBest').disabled=!!activeStudy||!best;
  if($('reportBest'))$('reportBest').disabled=!!activeStudy||!best;
  $('continueSearch').classList.toggle('hidden',!r.search||r.search.exhaustive||r.search.evaluated>=100000);
  $('exportOptimization').href='/api/research/export?id='+r.id;
  const key=$('resultSort').value;
  let rows,total;
  try{
    const page=await api(`/api/research/rows?id=${encodeURIComponent(r.id)}&sort=${encodeURIComponent(key)}&direction=${optimizationDirection}&offset=${optimizationPage*25}&valid_only=${$('validOnly').checked?1:0}`);
    if(sequence!==optimizationRenderSequence)return;
    rows=page.rows;total=page.total;
  }catch(e){if(sequence===optimizationRenderSequence)error(e.message);return;}
  $('sortDirection').textContent=optimizationDirection===1?'↑ Меньше':'↓ Больше';
  $('optimizationBody').innerHTML=rows.map(x=>{
    const p=x.parameters,m=x.metrics;
    return `<tr class="${x.id===r.best_id?'best-result':''}"><td>${x.id===r.best_id?'★ ':''}${x.id}</td><td>${num(p.lower,quoteDigits(quote)===8?8:2)} / ${num(p.upper,quoteDigits(quote)===8?8:2)}</td><td>${p.intervals}</td>`+
      (x.valid?`<td class="${m.total_pnl>=0?'positive':'negative'}">${num(m.total_pnl,quoteDigits(quote)===8?8:4)}</td><td>${num(m.return_pct)}</td><td>${num(m.max_drawdown_pct)}</td><td>${num(m.fees_quote,quoteDigits(quote)===8?8:4)}</td><td>${m.cycles}</td><td class="candidate-options">${esc(formatCandidateOptions(p))}</td><td><button class="small-button" data-open-result="${x.id}" aria-label="Открыть вариант ${x.id}">Открыть</button> <button class="small-button" data-report-row="${x.id}" aria-label="Отчёт по варианту ${x.id}">Отчёт</button></td>`:
        `<td colspan="7" class="invalid-result">${esc(x.error)}</td>`)+`</tr>`;
  }).join('')||'<tr><td colspan="10" class="empty-cell">Нет строк.</td></tr>';
  $('optimizationPageInfo').textContent=`${total?optimizationPage*25+1:0}–${Math.min((optimizationPage+1)*25,total)} из ${total}`;
  $('optPrevious').disabled=optimizationPage===0;$('optNext').disabled=(optimizationPage+1)*25>=total;
}
async function openCombination(row){
  if(activeStudy)return;
  try{
    const job=await api('/api/research/open',{id:optimizationResult.id,row});
    busyStudy(job.id);$('studyStatus').textContent=job.message;pollStudy();
  }catch(e){error(e.message);}
}
async function createReportFor(sourceId,rowId=null){
  if(activeStudy)return;
  try{
    const job=await api('/api/reports/create',{source_id:sourceId,row_id:rowId,interval:state.interval==='1s'?'1m':state.interval});
    busyStudy(job.id);$('studyStatus').textContent=job.message;pollStudy();
  }catch(e){error(e.message);}
}
function initResearch(){
  if(!$('testStart').value)$('testStart').value=$('start').value;
  if(!$('testEnd').value)$('testEnd').value=$('end').value;
  commitTestPeriod();
  const controls=$('optimizationResearchControls');
  controls.append($('savedResearch').closest('.saved-research-label'));
  controls.append($('researchState'));
  controls.append($('researchProgress'));
  const reportButton=document.createElement('button');reportButton.id='createReport';reportButton.className='small-button';reportButton.textContent='Отчёт по расчёту';
  controls.append(reportButton);
  const ready=document.createElement('div');ready.id='reportReady';ready.className='notice hidden';controls.append(ready);
  const reportBest=document.createElement('button');reportBest.id='reportBest';reportBest.className='small-button';reportBest.textContent='Отчёт лидера';reportBest.disabled=true;$('openBest').after(reportBest);
  reportButton.onclick=()=>{if(state.resultId&&state.mode==='simulation')createReportFor(state.resultId);else if(optimizationResult?.best_id)createReportFor(optimizationResult.id,optimizationResult.best_id);else toast('Сначала выберите сохранённый бэктест или вариант оптимизации.');};
  reportBest.onclick=()=>{if(optimizationResult?.best_id)createReportFor(optimizationResult.id,optimizationResult.best_id);};
  $('applyTestPeriod').onclick=commitTestPeriod;
  ['testStart','testEnd'].forEach(id=>$(id).addEventListener('input',()=>{$('testPeriodError').textContent='';markResearchStale();}));
  $('calculate').onclick=()=>startStudy('simulation');
  $('startOptimization').onclick=()=>{
    try{
      const count=countCombinations();
      if(!Number.isFinite(count))throw Error('Проверьте диапазоны дополнительных параметров.');
      if(count>MAX_SEARCH_SPACE)throw Error('Пространство больше 500 000 вариантов. Увеличьте шаг или сузьте диапазоны.');
      startStudy('optimization',{...researchPayload(),ranges:ranges(),rank_by:$('rankMetric').value,holdout_pct:Number($('holdoutPart').value),search:searchOptions()});
    }
    catch(e){error(e.message);}
  };
  $('cancelStudy').onclick=async()=>{if(activeStudy)await api('/api/research/cancel',{id:activeStudy});};
  $('continueSearch').onclick=()=>{
    const r=optimizationResult;if(!r||activeStudy)return;
    const options={...searchOptions(),method:r.search.method,seed:r.search.seed};
    if(r.search.method==='genetic'){options.population_size=r.search.population_size;options.mutation_rate=r.search.mutation_rate;}
    startStudy('optimization',{settings:r.settings,start:r.manifest.start,end:r.manifest.end,ranges:r.ranges,
      rank_by:r.rank_by,holdout_pct:r.holdout_pct,search:options,resume_from:r.id});
  };
  $('historyMode').onclick=()=>{studyViewSequence++;state.mode='history';setModeButtons();markResearchStale();metrics();loadView();};
  $('simulationMode').onclick=()=>{if(state.resultId)loadComputed(state.resultId,false);else toast('Сначала задайте параметры и нажмите «Рассчитать».');};
  $('savedResearch').onchange=()=>{const selected=$('savedResearch').selectedOptions[0];if(!selected?.value)return;if(selected.dataset.kind==='zones'){
    if(typeof zoneLoadResult==='function')zoneLoadResult(selected.value).then(()=>{document.querySelector('#zoneWorkspace').scrollIntoView({behavior:'smooth',block:'start'});}).catch(e=>error(e.message));
  }else loadComputed(selected.value,true);};
  $('resultSort').onchange=()=>{optimizationPage=0;optimizationDirection=['max_drawdown_pct','fees_quote','lower','upper','intervals'].includes($('resultSort').value)?1:-1;renderOptimization();};
  $('sortDirection').onclick=()=>{optimizationDirection*=-1;renderOptimization();};
  $('validOnly').onchange=()=>{optimizationPage=0;renderOptimization();};
  $('openBest').onclick=()=>{if(optimizationResult?.best_id)openCombination(optimizationResult.best_id);};
  $('optimizationBody').onclick=event=>{const button=event.target.closest('[data-open-result]'),report=event.target.closest('[data-report-row]');if(button)openCombination(Number(button.dataset.openResult));else if(report)createReportFor(optimizationResult.id,Number(report.dataset.reportRow));};
  $('optPrevious').onclick=()=>{optimizationPage--;renderOptimization();};$('optNext').onclick=()=>{optimizationPage++;renderOptimization();};
  for(const [key,prefix,enabled,fields] of OPTIONAL_PRICE_AXES){
    const checkbox=$(enabled),controls=$(fields);
    checkbox.addEventListener('change',()=>{
      controls.classList.toggle('hidden',!checkbox.checked);
      const sourceId={trigger_price:'triggerPrice',take_profit:'takeProfit',stop_loss:'stopLoss'}[key];
      const current=Number($(sourceId).value);
      if(checkbox.checked&&current>0){
        $('opt'+prefix+'Min').value=String(current);$('opt'+prefix+'Max').value=String(current);
        $('opt'+prefix+'Step').value=String(state.profile.price_tick||Math.max(current*.001,.00000001));
      }
      countCombinations();
    });
  }
  $('optimizeSellOnStop').addEventListener('change',countCombinations);
  document.querySelectorAll('.optional-range input,.range-table input').forEach(input=>input.addEventListener('input',countCombinations));
  document.querySelectorAll('.search-budget input,.search-budget select').forEach(input=>input.addEventListener('input',countCombinations));
  document.querySelectorAll('#gridForm input,#gridForm select,#start,#end').forEach(input=>input.addEventListener('input',markResearchStale));
  $('restoreReference').addEventListener('click',markResearchStale);
  if(state.profile)researchProfileChanged();refreshStudies();
}
document.addEventListener('DOMContentLoaded',initResearch);


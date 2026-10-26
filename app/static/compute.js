'use strict';
let computeNodes=[],computeTimer=null,computeLoading=false,computeFailures=0;
const computeStatus={unknown:'Не проверен',online:'Готов',busy:'Вычисляет',offline:'Нет связи',incompatible:'Другая версия движка'};

function computeMonitorGroups(data){
  const monitor=data.monitor,execution=monitor?.execution;
  const sources=execution?(execution.nodes||[execution]):[];
  const groups=sources.map(source=>{
    const local=source.mode!=='remote',id=source.id||(local?'local':'remote');
    const node=(data.nodes||[]).find(n=>n.id===id);
    return {...source,id,local,name:local?'Этот компьютер':(source.name||node?.name||'Компьютер LAN'),
      hardware:local?(data.local.hardware||{}):(source.hardware||{}),
      active:monitor.job_status==='running',workers:(source.workers||[]).map(w=>({...w})),
      state:source.state||(monitor.job_status==='running'?'running':'finished')};
  });
  if(!groups.some(g=>g.local))groups.unshift({id:'local',local:true,name:'Этот компьютер',hardware:data.local.hardware||{},
    capacity:data.local.recommended_workers,active:false,state:'not_started',workers:[]});
  for(const node of data.nodes||[])if(!groups.some(g=>g.id===node.id))groups.push({id:node.id,name:node.name,
    capacity:node.slots,local:false,hardware:{},active:false,state:node.enabled?'not_used':'paused',workers:[]});
  for(const group of groups){
    group.capacity=Math.max(1,Number(group.capacity)||1);
    const slots=new Set(group.workers.map(w=>w.slot));
    for(let slot=1;slot<=group.capacity;slot++)if(!slots.has(slot))group.workers.push({slot,pid:null,
      state:group.active?'starting':(group.state==='paused'?'paused':'not_started'),assigned:0,completed:0});
    group.workers.sort((a,b)=>a.slot-b.slot);
    group.busy=group.active&&group.state!=='offline'?group.workers.filter(w=>w.state==='running').length:0;
  }
  return groups;
}
function computeWorkerDisplay(worker,group){
  const stale=group.active&&worker.state==='running'&&(!Number.isFinite(worker.age_seconds)||worker.age_seconds>5);
  let label={running:'Вычисляет',idle:'Готов',stopped:'Завершён',cancelled:'Отменён',error:'Ошибка',
    starting:'Ожидает задания',not_started:'Не запущен',paused:'Приостановлен'}[worker.state]||'Нет данных';
  if(stale)label='Нет свежих данных';
  if(group.state==='offline')label='Нет связи';
  if(!group.active&&worker.state==='running')label='Прерван';
  const live=group.active&&group.state!=='offline'&&!stale&&worker.state==='running';
  return {label,stale,cpu:live&&Number.isFinite(worker.cpu_pct)?worker.cpu_pct:null,
    progress:Number.isFinite(worker.progress_pct)?Math.max(0,Math.min(100,worker.progress_pct)):null,
    live,warning:stale||group.state==='offline'||worker.state==='error'};
}
function computeDuration(seconds){
  if(!Number.isFinite(seconds))return '—';
  const value=Math.max(0,Math.floor(seconds));
  return [Math.floor(value/3600),Math.floor(value/60)%60,value%60].map(n=>String(n).padStart(2,'0')).join(':');
}
function renderComputeMonitor(data){
  const holder=$('computeMonitor');if(!holder)return;
  const prior=new Map([...holder.querySelectorAll('[data-monitor-group]')].map(el=>[el.dataset.monitorGroup,el.open]));
  holder.classList.remove('is-stale');
  const groups=computeMonitorGroups(data),monitor=data.monitor;
  $('computeMonitorState').textContent=monitor?
    `${monitor.job_status==='running'?'Текущий запуск':'Итог последнего запуска'} · ${monitor.symbol||''} · обновлено ${new Date().toLocaleTimeString('ru-RU')}`:
    'Запустите оптимизацию: здесь появятся работающие процессы. Обновление каждую секунду.';
  holder.innerHTML=groups.map(group=>{
    const hardware=group.hardware,ram=hardware.memory_bytes?` · RAM ${num(hardware.memory_bytes/1073741824,1)} ГБ`:'';
    const equipment=hardware.processor?`${hardware.processor}${hardware.logical_processors?' · '+hardware.logical_processors+' лог. ЦП':''}${ram}`:(group.local?`${data.local.logical_processors} логических процессоров`:'Компьютер локальной сети');
    const state=group.state==='offline'?'Нет связи':group.state==='uploading'?'Передача истории':
      group.state==='preparing'?'Подготовка':group.active?`${group.busy} / ${group.capacity} занято`:
      group.state==='not_started'?'Не участвует в расчёте':group.state==='paused'?'Приостановлен':'Последний запуск';
    const opened=prior.has(group.id)?prior.get(group.id):(group.local||group.active);
    const occupancy=group.active?Math.min(100,group.busy/group.capacity*100):0;
    const ping=!group.local&&Number.isFinite(group.latency_ms)?` · отклик HTTP ${num(group.latency_ms,1)} мс`:'';
    const rows=group.workers.map(worker=>{
      const display=computeWorkerDisplay(worker,group),task=worker.task_id??worker.last_task_id;
      const taskText=task===null||task===undefined?'—':`${worker.state==='running'?'№':'посл. №'}${task}`;
      const progress=display.progress===null?'—':`${num(display.progress,1)}%`;
      return `<tr class="${display.live?'worker-running':''}"><td><strong>Агент ${String(worker.slot).padStart(2,'0')}</strong><span class="tiny muted worker-pid">${worker.pid?'PID '+Number(worker.pid):'Процесс не запущен'}</span></td><td>${esc(taskText)}</td><td><div class="worker-progress ${display.stale?'worker-stale':''}" title="Обработано ${num(worker.processed||0,0)} из ${num(worker.total||0,0)} свечей"><div class="worker-progress-track"><span style="width:${display.progress??0}%"></span></div><span>${progress}</span></div></td><td class="worker-cpu" title="CPU вычислительного процесса; 100% соответствует одному логическому процессору. В последовательном режиме измеряется вычислительный поток.">${display.cpu===null?'—':num(display.cpu,1)+'%'}</td><td>${num(worker.assigned||0,0)} / <strong>${num(worker.completed||0,0)}</strong>${worker.cancelled||worker.failed?`<span class="tiny muted worker-pid">Отменено ${num(worker.cancelled||0,0)} · ошибок ${num(worker.failed||0,0)}</span>`:''}</td><td>${computeDuration(worker.elapsed_seconds)}</td><td class="worker-status ${display.warning?'worker-warning':display.live?'positive':'muted'}">${esc(display.label)}</td></tr>`;
    }).join('');
    return `<details class="worker-group" data-monitor-group="${esc(group.id)}"${opened?' open':''}><summary><span class="worker-group-machine"><strong>${esc(group.name)}</strong><span class="tiny muted">${esc(equipment)}</span></span><span class="worker-group-load"><span>${esc(state)}</span><span class="worker-occupancy"><i style="width:${occupancy}%"></i></span></span><span class="tiny muted worker-group-totals">Готово ${num(group.completed||0,0)}${esc(ping)}</span></summary><div class="table-scroll"><table class="worker-table"><thead><tr><th>Исполнитель</th><th>Задание</th><th>Прогресс прохода</th><th title="Измеренная загрузка процесса на одно логическое ядро">CPU</th><th>Выдано / готово</th><th>Время прохода</th><th>Состояние</th></tr></thead><tbody>${rows}</tbody></table></div></details>`;
  }).join('');
}

function restoreComputeControls(options){
  $('computeLocal').checked=options.use_local!==false;
  $('computeRemote').checked=options.use_remote===true;
  $('computeWorkers').value=String(options.workers??0);
  computeControlsChanged();
}
function computeControlsChanged(){
  const local=$('computeLocal').checked,remote=$('computeRemote').checked,n=Number($('computeWorkers').value);
  $('computeWorkers').disabled=!local;
  $('computeHint').textContent=!local&&!remote?'Включите хотя бы один источник вычислений.':
    `${local?(n===0?'Локально: автоматическое число процессов':n===1?'Локально: последовательный эталон':`Локально: ${n} процессов`):'Локальные вычисления отключены'}${remote?' · подключены разрешённые узлы локальной сети':''}. Каждый вариант проходит полный исследуемый период.`;
  localStorage.setItem('spotgrid-compute',JSON.stringify({workers:n,use_local:local,use_remote:remote}));
}
function computeOverview(data){
  $('computeCpu').textContent=`${data.local.logical_processors} логических процессоров`;
  $('computeLocalSummary').textContent=`Автоматически: ${data.local.recommended_workers} агентов. Количество и использование сети задаются в настройках оптимизации.`;
  const job=data.active,s=job?.search;
  $('computeActivity').textContent=job?`${job.symbol} · ${num(job.done||0,0)} / ${num(job.total||0,0)} новых оценок`:'Нет активной оптимизации';
  $('computeProgress').textContent=s?`Всего ${num(s.evaluated||0,0)}, из кэша ${num(s.reused||0,0)} · ${num(s.passes_per_minute||0,1)} прох./мин · ёмкость ${s.capacity||1} агентов`:'Завершённые оценки сохраняются и используются при продолжении.';
}
function renderComputeNodes(){
  if($('computeNodes').contains(document.activeElement))return;
  $('computeNodes').innerHTML=computeNodes.map(node=>`<tr data-compute-node="${esc(node.id)}"><td><strong>${esc(node.name)}</strong><br><span class="tiny muted">${esc(node.url)}</span></td><td><input class="compute-slots" type="number" min="1" max="61" value="${Number(node.slots)}" aria-label="Число исполнителей ${esc(node.name)}"></td><td><span class="${node.connected?'positive':'muted'}">${node.enabled?(computeStatus[node.status]||'Не проверен'):'Приостановлен'}</span></td><td>${num(node.completed||0,0)}</td><td>${node.latency_ms===undefined?'—':num(node.latency_ms,1)+' мс'}</td><td class="compute-actions"><button type="button" data-compute-action="probe" class="small-button">Проверить</button><button type="button" data-compute-action="toggle" class="small-button">${node.enabled?'Пауза':'Включить'}</button><button type="button" data-compute-action="delete" class="small-button">Удалить</button></td></tr>`).join('')||'<tr><td colspan="6" class="empty-cell">Добавьте другой ПК, чтобы использовать его ядра в общем поиске.</td></tr>';
}
async function fetchComputeSnapshot(){
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),4000);
  try{
    const response=await fetch('/api/compute/agents',{signal:controller.signal,cache:'no-store'});
    const data=await response.json();
    if(!response.ok)throw Error(data.error||`HTTP ${response.status}`);
    return data;
  }finally{clearTimeout(timer);}
}
async function loadCompute(){
  clearTimeout(computeTimer);
  if(computeLoading)return;
  if(document.hidden){if(state.tab==='compute')computeTimer=setTimeout(loadCompute,3000);return;}
  computeLoading=true;
  try{
    const data=await fetchComputeSnapshot();computeNodes=data.nodes;computeOverview(data);renderComputeNodes();renderComputeMonitor(data);computeFailures=0;
  }catch(e){
    computeFailures++;
    $('computeMonitorState').textContent='Нет связи с сервисом. Данные устарели; подключение будет повторено автоматически.';
    $('computeMonitor').classList.add('is-stale');
    $('computeMonitor').querySelectorAll('.worker-cpu').forEach(el=>el.textContent='—');
    $('computeMonitor').querySelectorAll('.worker-status').forEach(el=>{el.textContent='Нет свежих данных';el.classList.remove('positive');el.classList.add('worker-warning');});
  }finally{
    computeLoading=false;
    if(state.tab==='compute')computeTimer=setTimeout(loadCompute,computeFailures?Math.min(10000,1000*2**computeFailures):1000);
  }
}
async function computeNodeAction(action,node,slots){
  $('computeError').textContent='';
  if(action==='delete')await api('/api/compute/agents/delete',{id:node.id});
  else if(action==='probe')await api('/api/compute/agents/probe',{id:node.id});
  else await api('/api/compute/agents/update',{id:node.id,enabled:action==='toggle'?!node.enabled:node.enabled,slots});
  await loadCompute();
}
function initCompute(){
  for(let n=2;n<=61;n++)$('computeWorkers').add(new Option(String(n),String(n)));
  try{const saved=JSON.parse(localStorage.getItem('spotgrid-compute')||'null');if(saved)restoreComputeControls(saved);}catch{/* Use defaults if stored preferences are damaged. */}
  computeControlsChanged();
  for(const id of ['computeLocal','computeRemote','computeWorkers'])$(id).addEventListener('change',computeControlsChanged);
  $('openCompute').onclick=()=>{tab('compute');$('tab-compute').scrollIntoView({behavior:'smooth',block:'start'});};
  $('refreshCompute').onclick=loadCompute;
  $('computeNodeForm').onsubmit=async event=>{
    event.preventDefault();$('computeError').textContent='';$('computeAddNode').disabled=true;
    try{
      await api('/api/compute/agents/add',{name:$('computeNodeName').value.trim(),url:$('computeNodeUrl').value.trim(),
        token:$('computeNodeToken').value,slots:Number($('computeNodeSlots').value),cert_sha256:$('computeNodeCert').value.trim()});
      $('computeNodeToken').value='';await loadCompute();toast('Узел добавлен. Нажмите «Проверить» для проверки подключения.');
    }catch(e){$('computeError').textContent=e.message;}
    finally{$('computeAddNode').disabled=false;}
  };
  $('computeNodes').onclick=async event=>{
    const button=event.target.closest('[data-compute-action]');if(!button)return;
    const row=button.closest('[data-compute-node]'),node=computeNodes.find(n=>n.id===row.dataset.computeNode);
    button.disabled=true;
    try{await computeNodeAction(button.dataset.computeAction,node,Number(row.querySelector('.compute-slots').value));}
    catch(e){$('computeError').textContent=e.message;button.disabled=false;}
  };
  $('computeNodes').onchange=async event=>{
    if(!event.target.matches('.compute-slots'))return;
    const node=computeNodes.find(n=>n.id===event.target.closest('[data-compute-node]').dataset.computeNode);
    try{await computeNodeAction('slots',node,Number(event.target.value));}catch(e){$('computeError').textContent=e.message;}
  };
  loadCompute();
  document.addEventListener('visibilitychange',()=>{if(!document.hidden&&state.tab==='compute')loadCompute();});
}
document.addEventListener('DOMContentLoaded',initCompute);

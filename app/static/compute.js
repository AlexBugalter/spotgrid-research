'use strict';
let computeNodes=[],computeTimer=null;
const computeStatus={unknown:'Не проверен',online:'Готов',busy:'Вычисляет',offline:'Нет связи',incompatible:'Другая версия движка'};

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
  $('computeNodes').innerHTML=computeNodes.map(node=>`<tr data-compute-node="${esc(node.id)}"><td><strong>${esc(node.name)}</strong><br><span class="tiny muted">${esc(node.url)}</span></td><td><input class="compute-slots" type="number" min="1" max="61" value="${Number(node.slots)}" aria-label="Число исполнителей ${esc(node.name)}"></td><td><span class="${node.connected?'positive':'muted'}">${node.enabled?(computeStatus[node.status]||'Не проверен'):'Приостановлен'}</span></td><td>${num(node.completed||0,0)}</td><td>${node.latency_ms===undefined?'—':num(node.latency_ms,1)+' мс'}</td><td class="compute-actions"><button type="button" data-compute-action="probe" class="small-button">Проверить</button><button type="button" data-compute-action="toggle" class="small-button">${node.enabled?'Пауза':'Включить'}</button><button type="button" data-compute-action="delete" class="small-button">Удалить</button></td></tr>`).join('')||'<tr><td colspan="6" class="empty-cell">Добавьте другой ПК, чтобы использовать его ядра в общем поиске.</td></tr>';
}
async function loadCompute(){
  clearTimeout(computeTimer);
  try{
    const data=await api('/api/compute/agents');computeNodes=data.nodes;computeOverview(data);renderComputeNodes();
    if(state.tab==='compute')computeTimer=setTimeout(loadCompute,3000);
  }catch(e){$('computeError').textContent=e.message;}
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
}
document.addEventListener('DOMContentLoaded',initCompute);

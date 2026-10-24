'use strict';

function cleanupDate(value){return value?String(value).slice(0,16).replace('T',' '):'—';}
function cleanupResearchLabel(job){
  const kind=job.kind==='optimization'?({adaptive:'Обзор',full:'Перебор',genetic:'Генетический'}[job.search_method]||'Оптимизация'):'Расчёт';
  return `${kind} · ${job.symbol||'—'} · ${cleanupDate(job.created_at)} UTC`;
}
async function loadManagement(){
  const researchBody=$('researchCleanupBody'),reportsBody=$('reportCleanupBody');
  try{
    const [jobs,reports]=await Promise.all([api('/api/research/jobs'),api('/api/reports')]);
    const saved=jobs.filter(x=>['simulation','optimization'].includes(x.kind)&&x.status!=='running');
    researchBody.innerHTML=saved.map(x=>`<tr><td>${x.kind==='optimization'?'Оптимизация':'Расчёт'}</td><td>${esc(x.symbol||'—')}</td><td>${esc(cleanupDate(x.created_at))}</td><td><button class="danger-button delete-record" data-delete-research="${esc(x.id)}" data-label="${esc(cleanupResearchLabel(x))}">Удалить</button></td></tr>`).join('')||'<tr><td class="empty-cell" colspan="4">Сохранённых расчётов нет.</td></tr>';
    reportsBody.innerHTML=reports.slice(0,100).map(x=>`<tr><td><a href="${esc(x.report_url)}" target="_blank" rel="noopener">${esc(x.title||'Отчёт')}</a></td><td>${esc(x.symbol||'—')}</td><td>${esc(cleanupDate(x.created_at))}</td><td><button class="danger-button delete-record" data-delete-report="${esc(x.id)}" data-label="${esc(x.title||'Отчёт')}">Удалить</button></td></tr>`).join('')||'<tr><td class="empty-cell" colspan="4">Сохранённых отчётов нет.</td></tr>';
  }catch(error){
    researchBody.innerHTML=`<tr><td class="empty-cell" colspan="4">${esc(error.message)}</td></tr>`;
    reportsBody.innerHTML=`<tr><td class="empty-cell" colspan="4">${esc(error.message)}</td></tr>`;
  }
}
async function removeSavedResearch(button){
  const id=button.dataset.deleteResearch,label=button.dataset.label;
  if(!confirm(`Удалить расчёт «${label}»? Его созданные отчёты останутся. Это действие нельзя отменить.`))return;
  button.disabled=true;
  try{await api('/api/research/delete',{id});toast('Расчёт удалён.');researchWasDeleted(id);await loadManagement();}
  catch(error){toast('Не удалось удалить расчёт: '+error.message);button.disabled=false;}
}
async function removeSavedReport(button){
  const id=button.dataset.deleteReport,label=button.dataset.label;
  if(!confirm(`Удалить отчёт «${label}»? Исходный расчёт останется. Это действие нельзя отменить.`))return;
  button.disabled=true;
  try{await api('/api/reports/delete',{id});toast('Отчёт удалён.');await loadManagement();}
  catch(error){toast('Не удалось удалить отчёт: '+error.message);button.disabled=false;}
}
document.addEventListener('DOMContentLoaded',()=>{
  $('refreshManagement').onclick=loadManagement;
  $('researchCleanupBody').onclick=event=>{const button=event.target.closest('[data-delete-research]');if(button)removeSavedResearch(button);};
  $('reportCleanupBody').onclick=event=>{const button=event.target.closest('[data-delete-report]');if(button)removeSavedReport(button);};
  $('clearLogs').onclick=async()=>{
    if(!confirm('Очистить содержимое файлов журналов *.log? Расчёты, отчёты и котировки сохранятся.'))return;
    const button=$('clearLogs');button.disabled=true;$('logCleanupStatus').textContent='Очистка…';
    try{const result=await api('/api/logs/clear',{});$('logCleanupStatus').textContent=`Очищено файлов: ${result.cleared}; пропущено: ${result.skipped}.`;toast('Журналы очищены.');}
    catch(error){$('logCleanupStatus').textContent='';toast('Не удалось очистить журналы: '+error.message);}
    finally{button.disabled=false;}
  };
});

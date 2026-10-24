'use strict';
let pairCatalog=null,pairCatalogSequence=0;

function updatePairUnits(){
  const p=state.profile;if(!p)return;
  document.querySelectorAll('.quote-unit').forEach(el=>el.textContent=p.quote_asset);
  $('triggerPrice').placeholder='Цена активации, '+p.quote_asset;
  $('grids').max=p.venue==='bybit'?200:500;$('optGridsMax').max=$('grids').max;
  $('pairEvidenceBadge').textContent=p.custom?'Новая пара':'Эталон пользователя';
  $('referenceTitle').textContent=p.custom?'Данные пары':'Подтверждённая конфигурация';
  $('restoreReference').textContent=p.custom?'Сбросить параметры':'Эталон бота ↗';
}
function seedPairPrices(price){
  if(!state.profile?.custom||!price||$('lower').value||$('upper').value)return;
  const digits=priceDigits(price);
  $('lower').value=(price*.9).toFixed(digits);$('upper').value=(price*1.1).toFixed(digits);
  $('grids').value=20;state.preview=true;
  for(const [prefix,id] of [['Lower','lower'],['Upper','upper']]){
    const center=Number($(id).value),delta=Math.max(10**-digits,Number((center*.02).toFixed(digits)));
    $('opt'+prefix+'Min').value=(center-delta).toFixed(digits);
    $('opt'+prefix+'Max').value=(center+delta).toFixed(digits);
    $('opt'+prefix+'Step').value=delta.toFixed(digits);
  }
  formHints();countCombinations();drawPrice();
  toast('Диапазон предложен от первой цены периода. Укажите капитал в '+state.profile.quote_asset+' и проверьте границы.');
}
async function loadPairCatalog(refresh=false){
  const sequence=++pairCatalogSequence,venue=$('pairVenue').value;
  $('pairError').textContent='';$('pairCatalogStatus').textContent='Загрузка каталога spot-пар…';
  $('pairChoices').disabled=true;$('confirmPair').disabled=true;$('refreshPairCatalog').disabled=true;
  try{
    const data=refresh?await api('/api/markets/refresh',{venue}):await api('/api/markets?venue='+venue);
    if(sequence!==pairCatalogSequence)return;
    pairCatalog=data;
    const quotes=[...new Set(data.pairs.map(p=>p.quote_asset))].sort();
    $('pairQuote').innerHTML='<option value="">Все валюты</option>'+quotes.map(q=>`<option value="${esc(q)}">${esc(q)}</option>`).join('');
    filterPairs();
  }catch(e){$('pairError').textContent=e.message;}
  finally{if(sequence===pairCatalogSequence){$('pairChoices').disabled=false;$('refreshPairCatalog').disabled=false;}}
}
function filterPairs(){
  if(!pairCatalog)return;
  const query=$('pairSearch').value.toUpperCase().replace(/[^A-Z0-9]/g,''),quote=$('pairQuote').value;
  const rank=p=>p.symbol===query?0:p.base_asset===query?1:p.symbol.startsWith(query)?2:3;
  const matches=pairCatalog.pairs.filter(p=>(!quote||p.quote_asset===quote)&&p.symbol.includes(query))
    .sort((a,b)=>rank(a)-rank(b)||a.symbol.localeCompare(b.symbol));
  const shown=matches.slice(0,200);
  $('pairChoices').innerHTML=shown.map(p=>`<option value="${esc(p.symbol)}">${esc(p.base_asset+' / '+p.quote_asset)} · ${esc(p.symbol)}</option>`).join('');
  if(shown.length)$('pairChoices').value=shown[0].symbol;
  $('confirmPair').disabled=!shown.length;
  $('pairCatalogStatus').textContent=`Найдено ${matches.length} из ${pairCatalog.pairs.length} активных spot-пар; показано ${shown.length}. Снимок ${pairCatalog.checked_at.slice(0,16).replace('T',' ')} UTC.`;
}
function initPairs(){
  $('addPair').onclick=()=>{
    $('pairVenue').value=state.profile?.venue||'binance';$('pairSearch').value='';
    $('pairDialog').showModal();loadPairCatalog();
  };
  $('pairVenue').onchange=()=>loadPairCatalog();$('pairQuote').onchange=filterPairs;
  $('pairSearch').oninput=filterPairs;$('refreshPairCatalog').onclick=()=>loadPairCatalog(true);
  $('confirmPair').onclick=async()=>{
    try{
      $('pairError').textContent='';$('confirmPair').disabled=true;
      const p=await api('/api/pairs',{venue:$('pairVenue').value,symbol:$('pairChoices').value});
      if(!state.profiles.some(x=>x.id===p.id))state.profiles.push(p);
      $('strategy').innerHTML=state.profiles.filter(x=>x.venue===p.venue).map(x=>`<option value="${esc(x.id)}">${esc(pairLabel(x))}</option>`).join('');
      setProfile(p.id);$('pairDialog').close();
      if(p.custom){tab('data');toast('Добавлена '+pairLabel(p)+'. Загрузите котировки и укажите капитал в '+p.quote_asset+'.');}
    }catch(e){$('pairError').textContent=e.message;}
    finally{$('confirmPair').disabled=false;}
  };
  if(state.profile)updatePairUnits();
}
document.addEventListener('DOMContentLoaded',initPairs);

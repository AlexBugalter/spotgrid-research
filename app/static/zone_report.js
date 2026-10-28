'use strict';
const fmt=(v,d=2)=>Number.isFinite(Number(v))?Number(v).toLocaleString('ru-RU',{minimumFractionDigits:d,maximumFractionDigits:d}):'—';
const date=t=>new Date(t*1000).toISOString().slice(0,19).replace('T',' ')+' UTC';
const safe=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const settingNames={venue:'Биржа',symbol:'Пара',lower:'Нижняя цена первой зоны',upper:'Верхняя цена первой зоны',
  intervals:'Сеток первой зоны',investment:'Начальный капитал',mode:'Режим сетки',fee_pct:'Комиссия maker, %',
  taker_fee_pct:'Комиссия taker, %',slippage_bps:'Проскальзывание, bps',reserve_pct:'Резерв quote, %',
  base_reserve_orders:'Резерв base, ордеров',path:'Путь цены внутри свечи',end_mode:'Завершение последней зоны',
  trigger_price:'Цена активации',take_profit:'Take Profit',stop_loss:'Stop Loss',
  sell_all_on_stop:'Продать base при остановке',trailing_up:'Trailing Up',base_asset:'Базовый актив',
  quote_asset:'Котируемый актив',price_tick:'Шаг цены',quantity_step:'Шаг количества',min_notional:'Мин. сумма ордера'};
const table=(heads,rows)=>`<div class="scroll"><table><thead><tr>${heads.map(x=>`<th>${safe(x)}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(x=>`<td>${safe(x)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
async function start(){
  const response=await fetch('data.json');if(!response.ok)throw Error('Не удалось прочитать сохранённые данные');
  const r=await response.json(),quote=r.settings.quote_asset,modes=r.policies;
  document.getElementById('subtitle').textContent=`${r.settings.venue.toUpperCase()} · ${r.settings.symbol} · ${date(r.start)} — ${date(r.end)} · ${quote}`;
  const measures=[['Начальный капитал','initial_equity'],['Конечный капитал','final_equity'],
    ['Общий PnL','total_pnl'],['Доходность, %','return_pct'],['Комиссии','fees_quote'],
    ['Издержки переходов¹','transition_cost_quote'],['Исполнения','fills'],['Просадка по закрытиям, %','max_close_drawdown_pct']];
  const activity=r.activity||{};
  measures.push(['Дней в работе','active_days'],['Дней вне ценового диапазона','outside_days']);
  document.getElementById('comparison').innerHTML=table(['Показатель','Продажа base','Перенос base и quote'],
    measures.map(([label,key])=>{
      const digits=key==='fills'?0:['active_days','outside_days'].includes(key)?2:6;
      const value=['active_days','outside_days'].includes(key)?activity[key]:null;
      return [label,fmt(value??modes.liquidate.metrics[key],digits),fmt(value??modes.carry.metrics[key],digits)];
    }));
  const settings=Object.entries(r.settings).filter(([k])=>!['strategy'].includes(k));
  document.getElementById('settings').innerHTML=settings.map(([key,value])=>`<div class="setting"><span>${safe(settingNames[key]||key)}</span><strong>${safe(value===null?'—':typeof value==='boolean'?value?'Да':'Нет':value)}</strong></div>`).join('');
  const stages=[];
  for(const [name,label] of [['liquidate','Продажа base'],['carry','Перенос активов']])for(const s of modes[name].stages){const b=s.bounds;
    stages.push([label,s.zone,date(b.start)+' — '+date(b.end),fmt(b.lower,8)+'–'+fmt(b.upper,8)+' · '+b.intervals,
      fmt(s.opening_equity,6),fmt(s.gap_pnl,6),fmt(s.pnl,6),fmt(s.fees_quote,6),fmt(s.transition_cost_quote,6),
      fmt(s.final_equity,6),fmt(s.base,8)]);}
  document.getElementById('stages').innerHTML=table(['Переход','Зона','Время','Диапазон · сетки','На входе','Разрыв','PnL этапа','Комиссии','Переход¹','На выходе','Остаток base'],stages);
  const trades=[];
  for(const [name,label] of [['liquidate','Продажа base'],['carry','Перенос активов']])for(const t of modes[name].trades)
    trades.push([label,t.zone,date(t.t),t.side,t.kind,fmt(t.quantity,8),fmt(t.price,8),fmt(t.fee_quote,8)]);
  document.getElementById('trades').innerHTML=table(['Переход','Зона','Время','Сторона','Причина','Количество','Цена','Комиссия '+quote],trades);
  document.getElementById('warnings').innerHTML=[...r.warnings,
    'Дни в работе — суммарная длительность выбранных зон. Дни вне диапазона — длительность свечей внутри этих зон, закрывшихся за верхней или нижней ценовой границей.',
    '¹ Издержки переходов уже включены в комиссии и PnL.'].map(w=>`<li>${safe(w)}</li>`).join('');
  const initial=modes.liquidate.metrics.initial_equity;
  const colors={profit:'#16c784',loss:'#ea3943'};
  const styles={liquidate:'solid',carry:'dash'};
  const labels={liquidate:'Продажа base',carry:'Перенос активов'};
  const curves=[];
  for(const [name,o] of Object.entries(modes)){
    const x=o.equity.map(p=>new Date(p.t*1000).toISOString()),pnl=o.equity.map(p=>p.value-initial);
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
  Plotly.newPlot('equity',curves,{paper_bgcolor:'#1e2329',plot_bgcolor:'#1e2329',font:{color:'#a8b2c1'},
    hovermode:'x unified',margin:{l:65,r:25,t:54,b:40},xaxis:{type:'date',gridcolor:'#343b46'},
    yaxis:{title:'PnL · '+quote,gridcolor:'#343b46',zeroline:true,zerolinecolor:'#687386',zerolinewidth:1},
    legend:{orientation:'h'}},{responsive:true,displaylogo:false});
}
document.addEventListener('DOMContentLoaded',()=>start().catch(e=>{document.getElementById('subtitle').textContent=e.message;}));

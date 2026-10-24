'use strict';
const $=id=>document.getElementById(id);let report,page=0,tradeSequence=0,helpSequence=0;
const utc=t=>new Date(t*1000).toISOString().replace('T',' ').slice(0,19)+' UTC';
const num=(v,d=6)=>v===null||v===undefined?'—':new Intl.NumberFormat('ru-RU',{maximumFractionDigits:d}).format(v);
const value=v=>v===null||v===undefined?'—':typeof v==='boolean'?(v?'Да':'Нет'):typeof v==='number'?num(v,10):String(v);
const REPORT_HELP={
  total_pnl:'Изменение стоимости портфеля за весь тест: итоговое эквити минус начальный капитал. Учитывает котируемый остаток и оценку базового актива по цене конца теста.',
  return_pct:'Общий PnL, выраженный в процентах от начального капитала. Это результат только выбранного исторического отрезка.',
  max_drawdown_pct:'Наибольшее падение эквити от предыдущего максимума в процентах. Эквити включает котируемый остаток и рыночную стоимость базового актива; внутрисвечные значения зависят от модели пути цены.',
  final_equity:'Стоимость портфеля в конце теста: quote cash плюс базовый актив, оценённый по последней цене закрытия. При режиме ликвидации учитываются условия продажи модели.',
  grid_profit_model:'Прибыль завершённых парных циклов сетки по внутренней модели. Может отличаться от общего PnL, который также отражает изменение стоимости оставшегося базового актива.',
  fees_quote:'Уплаченные комиссии, пересчитанные в котируемый актив для сводного отображения. Фактическая валюта списания указана в журнале исполнений.',
  fills:'Количество исполнений заявок, созданных симуляцией; это не число завершённых циклов.',
  cycles:'Количество завершённых парных циклов сетки. Открытая покупка без соответствующей продажи не считается закрытым циклом.',
  coverage_pct:'Доля найденных свечей ожидаемого интервала. 100% означает, что все временные интервалы теста представлены свечами; это не оценка точности исходных тиков.',
  missing_bars:'Число ожидаемых свечей, отсутствующих в загруженной истории на выбранном периоде и шаге.',
  bars:'Количество исходных свечей, использованных в этом отчёте после выбора периода и шага котировок.',
  symbol:'Торговый символ, по которому выполнен этот тест.',
  net_profit:'Чистый результат торговли за тест по общей стоимости портфеля: итоговое эквити минус начальный капитал.',
  gross_profit:'Сумма положительных результатов завершённых парных циклов до взаимного зачёта с убыточными циклами.',
  gross_loss:'Сумма отрицательных результатов завершённых парных циклов. Значение остаётся отрицательным.',
  profit_factor:'Сумма прибыли завершённых циклов, делённая на абсолютную сумму убытков. Выше 1 означает, что прибыль циклов превысила их убытки; без убытков показатель может быть бесконечным.',
  balance_max_drawdown:'Максимальное снижение свободного остатка котируемой валюты от его прежнего пика. При покупке базового актива quote cash уменьшается, поэтому это не обязательно торговый убыток.',
  balance_max_drawdown_pct:'Максимальное падение quote cash в процентах от его прежнего пика. Покупка базового актива также снижает этот остаток.',
  equity_max_drawdown:'Наибольшее падение стоимости всего портфеля от максимума в котируемой валюте. В отличие от quote cash, эквити включает оценку базового актива.',
  equity_max_drawdown_pct:'Наибольшее падение эквити от прежнего максимума в процентах. Значение отражает глубину просадки, а не только закрытый финансовый убыток.',
  recovery_factor:'Общий чистый PnL, делённый на максимальную абсолютную просадку эквити. При нулевой просадке показатель не определяется.',
  sharpe:'Годовой коэффициент Шарпа по доходностям исходных свечей: средний шаговый результат соотносится с его изменчивостью и приводится к году. Это историческая оценка; короткая или меняющая режим выборка может вводить в заблуждение.',
  completed_cycles:'Число однозначно сопоставленных закрытых циклов BUY → SELL. Незакрытые позиции сюда не входят.',
  winning_cycles:'Число завершённых циклов с положительным результатом после учтённых моделью затрат.',
  losing_cycles:'Число завершённых циклов с отрицательным результатом после учтённых моделью затрат.',
  win_rate_pct:'Процент прибыльных циклов среди всех завершённых циклов. Не показывает размер выигрыша или убытка.',
  expectancy:'Средний результат одного завершённого цикла: сумма результатов всех циклов, делённая на их количество.',
  best_cycle:'Наибольшая прибыль среди завершённых парных циклов.',
  worst_cycle:'Наибольший убыток среди завершённых парных циклов.',
  average_winning_cycle:'Средняя прибыль только среди прибыльных завершённых циклов.',
  average_losing_cycle:'Средний результат только среди убыточных завершённых циклов; обычно это отрицательное число.',
  max_win_streak:'Наибольшее число прибыльных завершённых циклов подряд.',
  average_win_streak:'Средняя длина последовательности прибыльных циклов.',
  max_loss_streak:'Наибольшее число убыточных завершённых циклов подряд.',
  average_loss_streak:'Средняя длина последовательности убыточных циклов.',
  min_holding_seconds:'Самое короткое время между покупкой и соответствующей закрывающей продажей. Точность ограничена шагом исторических данных.',
  average_holding_seconds:'Среднее время от покупки до соответствующей закрывающей продажи по завершённым циклам.',
  max_holding_seconds:'Самое длинное время от покупки до соответствующей закрывающей продажи. Точность ограничена шагом исторических данных.',
  realized_pnl:'Прибыль и убыток, уже зафиксированные исполненными сделками по модели.',
  unrealized_pnl:'Изменение стоимости ещё не закрытого базового актива относительно цены его приобретения, оценённое по последней цене теста.',
  max_drawdown_abs:'Наибольшее абсолютное падение эквити от максимума в котируемом активе.',
  turnover:'Суммарный денежный объём исполнений BUY и SELL за тест. Оборот сам по себе не является прибылью.',
  cash:'Текущий остаток котируемого актива, доступный по итогам симуляции.',
  base:'Остаток базового актива по итогам симуляции. Его стоимость меняется вместе с рыночной ценой.',
  quantity_per_buy:'Расчётное количество базового актива в одной сеточной покупке до округления правилами инструмента и влияния резерва.',
  blocked_orders:'Количество заявок, которые модель не смогла разместить из-за ограничений баланса, резерва или минимального размера.',
  reserve_refills:'Количество пополнений резерва базового актива, выполненных моделью для поддержания сеточных заявок.',
  outside_range_pct:'Доля свечей теста, в которых цена выходила за заданные нижнюю или верхнюю границы сетки.',
  buy_hold_equity:'Стоимость портфеля в конце теста при стратегии «купить и держать» на том же начальном капитале и с затратами модели.',
  buy_hold_return_pct:'Доходность стратегии «купить и держать» за тот же исторический период, рассчитанная моделью.',
  cash_equity:'Контрольный начальный капитал без совершения сделок. Нужен для сравнения с торговой стратегией.',
  strategy:'Идентификатор сохранённой стратегии источника. Это справочное поле для сверки; само по себе оно не меняет правила симуляции.',
  venue:'Биржа, чьи параметры и модель исполнения выбраны для этого теста.',
  base_asset:'Базовый актив пары — актив, который покупается или продаётся, например BTC в BTC/USDT.',
  quote_asset:'Котируемый актив пары — валюта, в которой задаются цена и стоимость портфеля, например USDT в BTC/USDT.',
  lower:'Нижняя граница цены сетки. Ниже неё сеточные заявки не размещаются, если дополнительные правила не задают иное.',
  upper:'Верхняя граница цены сетки. Выше неё сеточные заявки не размещаются, если дополнительные правила не задают иное.',
  intervals:'Количество промежутков между уровнями сетки. Оно влияет на расстояние между заявками и их расчётный размер.',
  investment:'Капитал, выделенный на запуск сетки в котируемом активе до распределения на заявки и резервы.',
  mode:'Способ размещения уровней: арифметическая сетка делит ценовой диапазон на равные абсолютные шаги; геометрическая — на равные процентные шаги.',
  fee_pct:'Комиссия maker, применяемая моделью к исполнению лимитной заявки. Реальная ставка зависит от аккаунта и условий биржи.',
  taker_fee_pct:'Комиссия taker, применяемая моделью там, где исполнение считается taker. Реальная ставка зависит от аккаунта и условий биржи.',
  slippage_bps:'Заданное проскальзывание в базисных пунктах; 1 б.п. равен 0,01%. Оно ухудшает расчётную цену исполнения.',
  reserve_pct:'Доля капитала, оставляемая в резерве котируемого актива и не направляемая сразу в сеточные заявки.',
  base_reserve_orders:'Размер резерва базового актива, выраженный в эквиваленте количества сеточных заявок.',
  price_tick:'Минимальный шаг цены, которым модель округляет цену заявки согласно правилам торговой пары.',
  quantity_step:'Минимальный шаг количества актива, которым модель округляет размер заявки.',
  min_notional:'Минимальная допустимая стоимость одной заявки в котируемом активе по настройкам инструмента.',
  path:'Предполагаемый порядок движения цены внутри свечи между Open, High, Low и Close. Он влияет на то, какие уровни модель считает достигнутыми; реальная последовательность внутри OHLC неизвестна.',
  end_mode:'Правило оценки остатков в конце периода: оставить базовый актив и оценить его по цене конца либо попытаться продать по правилам модели.',
  trigger_price:'Уровень цены, при достижении которого сетка активируется. Пустое значение означает отсутствие ценовой активации.',
  take_profit:'Цена, при достижении которой модель завершает сетку по правилу Take Profit.',
  stop_loss:'Цена, при достижении которой модель останавливает сетку по правилу Stop Loss.',
  sell_all_on_stop:'Показывает, продаёт ли модель оставшийся базовый актив при остановке сетки.',
  trailing_up:'Показывает, включён ли режим сдвига диапазона сетки вверх; поддержка и точность зависят от выбранной модели биржи.',
  ticks:'Количество биржевых тиков в исходных данных. Для этой свечной spot-модели тиковая статистика обычно недоступна.',
  margin_level:'Уровень маржи. Для спотовой торговли без заёмных средств неприменим.',
  swap:'Своп или плата за перенос позиции. Для спотовой торговли неприменим.',
  mfe_mae:'Максимальное благоприятное и неблагоприятное движение внутри сделки. OHLC-свечи не дают точной тиково́й последовательности для достоверного расчёта.',
  search_method:'Алгоритм, которым выбирался вариант параметров: полный перебор, обзор с уточнением или генетический поиск.',
  seed:'Начальное число генератора случайных вариантов. При тех же данных и настройках помогает повторить генетический поиск.',
  search_trials:'Максимальное число новых вариантов, которые разрешено оценить за один запуск поиска.',
  search_time:'Временной лимит одного запуска оптимизации; поиск остановится при достижении этого лимита или лимита вариантов.',
  search_evaluated:'Число уже оценённых вариантов в сохранённом исследовании.',
  search_space:'Общее число возможных сочетаний заданных диапазонов и шагов.',
  search_coverage:'Доля пространства параметров, уже проверенная оптимизацией. Частичный поиск не гарантирует глобально лучший вариант.',
  genetic_population:'Сколько вариантов алгоритм рассматривает в одном поколении. Большая популяция исследует больше сочетаний, но требует больше вычислений.',
  genetic_mutation:'Вероятность изменения отдельного параметра при создании нового варианта. Мутации помогают исследовать другие области диапазона.',
  genetic_generations:'Сколько поколений генетического поиска было начато; это не число уникальных проверенных вариантов.',
  search_range:'Диапазон подбора значения: минимум / максимум / шаг. Оптимизатор рассматривает только значения, заданные этими границами.'
};
function helpControl(label,key){
  const text=REPORT_HELP[key];if(!text)return null;
  const wrapper=document.createElement('span'),button=document.createElement('button'),popup=document.createElement('span');
  wrapper.className='report-help';button.type='button';button.className='help-trigger';button.textContent='?';
  button.setAttribute('aria-label',`Пояснение: ${label}`);button.setAttribute('aria-expanded','false');
  popup.id=`report-help-${++helpSequence}`;popup.className='help-popup';popup.setAttribute('role','tooltip');popup.hidden=true;popup.textContent=text;
  button.setAttribute('aria-describedby',popup.id);wrapper.append(button,popup);return wrapper;
}
function appendHelpLabel(container,label,key){container.append(document.createTextNode(label));const control=helpControl(label,key);if(control)container.append(control);}
function positionHelp(wrapper){
  const popup=wrapper.querySelector('.help-popup'),button=wrapper.querySelector('.help-trigger');if(!popup||!button)return;
  wrapper.classList.add('open');popup.hidden=false;button.setAttribute('aria-expanded','true');
  const anchor=button.getBoundingClientRect(),box=popup.getBoundingClientRect(),pad=12;
  const left=Math.max(pad,Math.min(anchor.left,window.innerWidth-box.width-pad));
  const below=window.innerHeight-anchor.bottom-pad>=box.height;
  const top=below?anchor.bottom+6:Math.max(pad,anchor.top-box.height-6);
  popup.style.left=`${left}px`;popup.style.top=`${top}px`;
}
function closeHelp(wrapper){if(!wrapper)return;wrapper.classList.remove('open');const popup=wrapper.querySelector('.help-popup'),button=wrapper.querySelector('.help-trigger');if(popup)popup.hidden=true;if(button)button.setAttribute('aria-expanded','false');}
function closeAllHelp(except=null){document.querySelectorAll('.report-help.open').forEach(wrapper=>{if(wrapper!==except)closeHelp(wrapper);});}
document.addEventListener('pointerover',event=>{if(event.pointerType!=='mouse')return;const wrapper=event.target.closest?.('.report-help');if(wrapper)positionHelp(wrapper);});
document.addEventListener('pointerout',event=>{if(event.pointerType!=='mouse')return;const wrapper=event.target.closest?.('.report-help');if(wrapper&&!wrapper.contains(event.relatedTarget)&&!wrapper.querySelector('.help-trigger')?.matches(':focus-visible'))closeHelp(wrapper);});
document.addEventListener('focusin',event=>{const button=event.target.closest?.('.help-trigger');if(button?.matches(':focus-visible')){const wrapper=button.closest('.report-help');closeAllHelp(wrapper);positionHelp(wrapper);}});
document.addEventListener('focusout',event=>{const wrapper=event.target.closest?.('.report-help');if(wrapper&&!wrapper.contains(event.relatedTarget))closeHelp(wrapper);});
document.addEventListener('click',event=>{const button=event.target.closest?.('.help-trigger');if(button){const wrapper=button.closest('.report-help'),wasOpen=wrapper.classList.contains('open'),hoverMouse=event.detail>0&&window.matchMedia('(hover: hover) and (pointer: fine)').matches;if(wasOpen&&hoverMouse){event.preventDefault();return;}closeAllHelp(wrapper);if(wasOpen)closeHelp(wrapper);else positionHelp(wrapper);event.preventDefault();return;}if(!event.target.closest?.('.report-help'))closeAllHelp();});
document.addEventListener('keydown',event=>{if(event.key==='Escape'){closeAllHelp();}});
function list(id,entries){$(id).replaceChildren(...entries.map(([label,v,key])=>{const row=document.createElement('div'),dt=document.createElement('dt'),dd=document.createElement('dd');appendHelpLabel(dt,label,key);dd.textContent=value(v);row.append(dt,dd);return row;}));}
function summaryDisplay(){
  const s=report.summary,sections=[];
  for(const section of s.sections){const box=document.createElement('div'),heading=document.createElement('h3'),grid=document.createElement('div');box.className='summary-section';heading.textContent=section.title;grid.className='summary-grid';for(const metric of section.metrics){const item=document.createElement('div'),label=document.createElement('span'),val=document.createElement('strong');item.className='summary-item';appendHelpLabel(label,metric.label,metric.key);let v=metric.value;if(v===null||v===undefined)v='Не рассчитано';else if(typeof v==='number'){if(metric.unit==='сек.')v=duration(v);else v=num(v,metric.unit==='%'?2:6);if(metric.unit)v=`${v} ${metric.unit}`;}val.textContent=v;item.append(label,val);grid.append(item);}box.append(heading,grid);sections.push(box);}
  $('summary').replaceChildren(...sections);$('summaryNotes').replaceChildren(...s.notes.map(text=>{const li=document.createElement('li');li.textContent=text;return li;}));
}
function duration(seconds){if(seconds===null||seconds===undefined)return 'Не рассчитано';seconds=Math.max(0,Math.round(seconds));const days=Math.floor(seconds/86400);seconds%=86400;const hours=Math.floor(seconds/3600);seconds%=3600;const minutes=Math.floor(seconds/60);seconds%=60;return `${days?days+' д ':''}${String(hours).padStart(2,'0')}:${String(minutes).padStart(2,'0')}:${String(seconds).padStart(2,'0')}`;}
function display(){
  const r=report,c=r.config,m=r.metrics,q=c.quote_asset||'USDT',base=c.base_asset||'',s=r.selection;
  $('subtitle').textContent=`${c.venue.toUpperCase()} · ${base}/${q} · ${utc(r.meta.start)} — ${utc(r.meta.end)} · статус: ${r.status}`;
  $('selection').textContent=s?
    `Выбран вариант №${s.row_id} исследования ${s.source_id}. Критерий запуска: ${s.rank_by}. ${s.was_launch_winner?'Лидер исходного запуска.':'Выбран пользователем; лидер запуска не подставлялся.'} ${s.search?`Метод ${s.search.method}; проверено ${num(s.search.coverage_pct,2)}% пространства. ${s.search.exhaustive?'Покрытие полное.':'Поиск частичный; глобальный максимум не доказан.'}`:''} Метрики повторного бэктеста сверены с сохранённой строкой.`:
    `Сохранённый бэктест ${r.meta.source_id}. Отчёт использует его настройки и исполнения; новый подбор параметров не выполнялся.`;
  const cards=[['Общий PnL',m.total_pnl,q,true,'total_pnl'],['Доходность',m.return_pct,'%',true,'return_pct'],['Максимальная просадка',m.max_drawdown_pct,'%',false,'max_drawdown_pct'],['Итоговый капитал',m.final_equity,q,false,'final_equity'],['Прибыль парных циклов',m.grid_profit_model,q,true,'grid_profit_model'],['Комиссии',m.fees_quote,q+' экв.',false,'fees_quote'],['Исполнения',m.fills,'шт.',false,'fills'],['Завершённые циклы',m.cycles,'шт.',false,'cycles']];
  $('metrics').replaceChildren(...cards.map(([label,v,unit,color,key])=>{const box=document.createElement('div'),caption=document.createElement('span'),strong=document.createElement('strong'),suffix=document.createElement('span');box.className='metric';appendHelpLabel(caption,label,key);strong.textContent=num(v,unit==='%'?2:(q==='BTC'?8:4));if(color)strong.className=v>=0?'positive':'negative';suffix.textContent=unit;box.append(caption,strong,suffix);return box;}));
  summaryDisplay();
  const labels={venue:'Биржа',symbol:'Торговая пара',base_asset:'Базовый актив',quote_asset:'Котируемый актив',lower:`Нижняя цена, ${q}`,upper:`Верхняя цена, ${q}`,intervals:'Количество интервалов',investment:`Начальный капитал, ${q}`,mode:'Режим сетки',fee_pct:'Maker fee, %',taker_fee_pct:'Taker fee, %',slippage_bps:'Проскальзывание, б.п.',reserve_pct:'Резерв quote, %',base_reserve_orders:'Резерв base, ордеров',price_tick:'Шаг цены',quantity_step:'Шаг количества',min_notional:`Минимальный ордер, ${q}`,path:'Путь внутри свечи',end_mode:'Завершение периода',trigger_price:'Цена активации',take_profit:'Take Profit',stop_loss:'Stop Loss',sell_all_on_stop:'Продажа base при остановке',trailing_up:'Трейлинг вверх'};
  const choices={mode:{arithmetic:'Арифметический',geometric:'Геометрический'},path:{olhc:'O → L → H → C',ohlc:'O → H → L → C',synthetic:'Синтетический OHLC · 48 подотрезков'},end_mode:{mark:'Оценка оставшихся активов',liquidate:'Продажа base в конце'}};
  list('settings',Object.entries(c).map(([k,v])=>[labels[k]||k,choices[k]?.[v]||v,k]));
  if(s?.search){const heading=document.createElement('h3'),dl=document.createElement('dl');heading.textContent='Настройки отбора результата';dl.id='searchDetails';$('searchSettings').replaceChildren(heading,dl);const search=s.search,entries=[['Метод',search.method,'search_method'],['Seed',search.seed,'seed'],['Новых оценок за запуск',search.max_trials,'search_trials'],['Лимит времени, секунд',search.time_limit_seconds,'search_time'],['Проверено всего',search.evaluated,'search_evaluated'],['Всего комбинаций',search.space_count,'search_space'],['Покрытие, %',search.coverage_pct,'search_coverage']];if(search.method==='genetic')entries.push(['Популяция',search.population_size,'genetic_population'],['Вероятность мутации гена, %',search.mutation_rate*100,'genetic_mutation'],['Начатых поколений',search.generations,'genetic_generations']);for(const [key,spec] of Object.entries(s.ranges||{}))entries.push([`Диапазон ${key}: от / до / шаг`,`${value(spec.min)} / ${value(spec.max)} / ${value(spec.step)}`,'search_range']);list('searchDetails',entries);}
  const metricLabels={final_equity:`Итоговый капитал, ${q}`,total_pnl:`Общий PnL, ${q}`,return_pct:'Доходность, %',max_drawdown_pct:'Максимальная просадка, %',max_drawdown_abs:`Максимальная просадка, ${q}`,realized_pnl:`Реализованный PnL, ${q}`,unrealized_pnl:`Нереализованный PnL, ${q}`,grid_profit_model:`Прибыль парных циклов, ${q}`,fees_quote:`Комиссии, ${q} экв.`,turnover:`Оборот, ${q}`,fills:'Исполнения',cycles:'Парные циклы',cash:`Остаток ${q}`,base:`Остаток ${base}`,quantity_per_buy:`Покупка на интервал, ${base}`,blocked_orders:'Неразмещённые заявки',reserve_refills:'Пополнения резерва',outside_range_pct:'Время вне диапазона, %',buy_hold_equity:`Buy & Hold капитал, ${q}`,buy_hold_return_pct:'Buy & Hold доходность, %',cash_equity:`Без торговли, ${q}`,bars:'Исходные свечи'};
  list('details',Object.entries(m).map(([k,v])=>[metricLabels[k]||k,v,k]));
  $('warnings').replaceChildren(...r.warnings.map(text=>{const li=document.createElement('li');li.textContent=text;return li;}));
  if(s){const h=s.holdout;$('holdout').textContent=h?.metrics?`Проверочный отрезок исходного лидера: ${utc(h.start)} — ${utc(h.end)}. PnL ${num(h.metrics.total_pnl,8)} ${q}, доходность ${num(h.metrics.return_pct,2)}%. Эти показатели сохранены в исходном исследовании и не пересчитывались при создании страницы.`:s.holdout_note;}
  list('provenance',[['ID отчёта',r.meta.id],['Создан',r.meta.created_at],['Исходное исследование',r.meta.source_id],['Выбранная строка',r.meta.selected_row_id],['Исходный шаг, секунд',r.manifest.base_seconds],['Шаг графика, секунд',r.chart.seconds],['SHA-256 исходных свечей',r.manifest.candles_sha256],['SHA-256 кода расчёта',r.manifest.code_sha256],['SHA-256 сохранённого источника',r.source_sha256]]);
  $('manifest').textContent=JSON.stringify({calculation:r.manifest,original:r.original_manifest,selection:r.selection},null,2);
  $('chartNote').textContent=r.chart.note;$('gridToggle').checked=r.chart.levels.length<=100;draw();loadTrades();
}
function draw(){
  const r=report,c=r.chart,iso=t=>new Date(t*1000).toISOString(),quote=r.config.quote_asset||'USDT';
  const data=[{type:'candlestick',name:'Цена',x:c.candles.map(b=>iso(b.t)),open:c.candles.map(b=>b.open),high:c.candles.map(b=>b.high),low:c.candles.map(b=>b.low),close:c.candles.map(b=>b.close),increasing:{line:{color:'#20bf90'}},decreasing:{line:{color:'#ff526d'}}}];
  for(const side of ['BUY','SELL']){const rows=c.markers.filter(t=>t.side===side);data.push({type:'scatter',mode:'markers',name:side==='BUY'?'Покупки':'Продажи',x:rows.map(t=>iso(t.t)),y:rows.map(t=>t.price),customdata:rows.map(t=>[t.count,t.quantity]),marker:{color:side==='BUY'?'#20bf90':'#ff526d',symbol:side==='BUY'?'triangle-up':'triangle-down',size:8},hovertemplate:'%{y}<br>Исполнений: %{customdata[0]}<br>Объём: %{customdata[1]}<extra></extra>'});}
  data.push({type:'scatter',mode:'lines',name:'Эквити',x:c.equity.map(p=>iso(p.t)),y:c.equity.map(p=>p.value),xaxis:'x2',yaxis:'y2',line:{color:'#f0b90b',width:1.5}},
    {type:'scatter',mode:'lines',name:'Просадка на закрытиях, %',x:c.equity.map(p=>iso(p.t)),y:c.equity.map(p=>p.drawdown),xaxis:'x3',yaxis:'y3',fill:'tozeroy',fillcolor:'#ff526d22',line:{color:'#ff526d',width:1}});
  const axis={gridcolor:'#343c48',zerolinecolor:'#343c48',tickfont:{size:10},automargin:true};
  Plotly.react('chart',data,{paper_bgcolor:'#1e232a',plot_bgcolor:'#1e232a',font:{family:'Segoe UI',color:'#99a6b9'},margin:{l:65,r:24,t:35,b:35},showlegend:true,legend:{orientation:'h',y:1.06},xaxis:{...axis,domain:[0,1],anchor:'y',rangeslider:{visible:false},showticklabels:false},xaxis2:{...axis,domain:[0,1],anchor:'y2',matches:'x',showticklabels:false},xaxis3:{...axis,domain:[0,1],anchor:'y3',matches:'x'},yaxis:{...axis,domain:[.46,1],title:{text:quote}},yaxis2:{...axis,domain:[.22,.39],title:{text:'Эквити'}},yaxis3:{...axis,domain:[0,.15],title:{text:'DD, %'}},shapes:($('gridToggle').checked?c.levels:[r.config.lower,r.config.upper]).map(level=>({type:'line',xref:'paper',x0:0,x1:1,yref:'y',y0:level,y1:level,line:{color:'#f0b90b55',dash:'dot',width:1}}))},{responsive:true,displaylogo:false,scrollZoom:true});
}
async function loadTrades(){const sequence=++tradeSequence;try{const response=await fetch(`statement-${String(page).padStart(4,'0')}.json`);if(!response.ok)throw Error('Не удалось загрузить страницу ведомости');const rows=await response.json();if(sequence!==tradeSequence)return;$('trades').replaceChildren(...rows.map(t=>{const tr=document.createElement('tr');if(t.row_type==='initial'||t.row_type==='total')tr.className='statement-'+t.row_type;const commission=t.commission===null||t.commission===undefined?'':`${num(t.commission,10)} ${t.commission_asset||''}`;const values=[t.t===null||t.t===undefined?'':utc(t.t),t.sequence||'',t.symbol||'',t.type||'',t.direction||'',t.quantity===null?'':num(t.quantity,10),t.price===null?'':num(t.price,10),t.order_id||'',commission,num(t.swap||0,10),num(t.profit||0,10),num(t.balance,10),t.comment||''];for(const text of values){const td=document.createElement('td');td.textContent=text;tr.append(td);}return tr;}));
  const total=report.statement_totals,q=report.config.quote_asset||'USDT',footer=$('statementTotal');footer.replaceChildren();const cells=['ИТОГО','','','','','','','',`${num(total.fees_quote,10)} ${q} экв.`,num(0,2),num(total.realized_pnl,10),num(total.cash,10),`Остаток базового актива: ${num(total.base,10)} ${report.config.base_asset||''}`];for(const text of cells){const td=document.createElement('td');td.textContent=text;footer.append(td);}
  const first=report.statement_fill_count?page*100+1:0,last=Math.min((page+1)*100,report.statement_fill_count);$('pageInfo').textContent=`${first}–${last} исполнений из ${report.statement_fill_count}`;$('previous').disabled=page===0;$('next').disabled=page+1>=report.statement_pages;}catch(e){$('reportError').textContent=e.message;}}
document.addEventListener('DOMContentLoaded',async()=>{try{const response=await fetch('data.json');if(!response.ok)throw Error('Данные отчёта не найдены');report=await response.json();display();$('gridToggle').onchange=draw;$('previous').onclick=()=>{page--;loadTrades();};$('next').onclick=()=>{page++;loadTrades();};$('printReport').onclick=()=>window.print();}catch(e){$('reportError').textContent=e.message;}});

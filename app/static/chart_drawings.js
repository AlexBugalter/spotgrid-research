'use strict';

const drawingNames={
  support:'Поддержка', resistance:'Сопротивление', level:'Горизонтальный уровень',
  fibonacci:'Коррекция Фибоначчи', cycles:'Временные циклы Фибоначчи',
  ...Object.fromEntries(Object.entries(extraDrawings).map(([type,tool])=>[type,tool.name])),
};
const fibonacciRatios=[0,.236,.382,.5,.618,.786,1];
const fibonacciCycles=[0,1,2,3,5,8,13,21,34,55,89,144];
const chartDrawings={key:null,items:[],pending:[],selected:null,drag:null};
const drawingDashes={solid:'',dashed:'6 4',dotted:'2 4'};

function drawingAppearance(item){
  const defaults={support:css('--green'),resistance:css('--red'),level:css('--accent'),fibonacci:'#a887ec',cycles:'#a887ec'};
  return {
    color:/^#[0-9a-f]{6}$/i.test(item.color||'')?item.color:defaults[item.type]||'#a887ec',
    width:[1,2,3,4].includes(item.width)?item.width:2,
    style:Object.hasOwn(drawingDashes,item.style)?item.style:['fibonacci','cycles'].includes(item.type)?'dashed':'solid',
  };
}

function updateDrawingObjectTools(){
  const item=chartDrawings.items[chartDrawings.selected];
  $('drawingObjectTools').classList.toggle('hidden',!item);
  if(!item)return;
  const style=drawingAppearance(item);
  $('drawingColor').value=style.color;
  $('drawingWidth').value=String(style.width);
  $('drawingStyle').value=style.style;
  const lock=$('toggleDrawingLock');
  lock.setAttribute('aria-pressed',String(Boolean(item.locked)));
  lock.textContent=item.locked?'Открепить':'Закрепить';
}

function selectDrawingObject(index){
  chartDrawings.selected=chartDrawings.items[index]?index:null;
  $('chartSavedDrawing').value=chartDrawings.selected===null?'':String(chartDrawings.selected);
  updateDrawingObjectTools();
  updateTradingZones();
}

function beginDrawingObjectDrag(event,point,overlay){
  const target=event.target.closest('[data-drawing-index]');
  if(!target||event.button!==0)return false;
  const index=Number(target.dataset.drawingIndex);
  const item=chartDrawings.items[index];
  if(!item)return false;
  const anchor=target.dataset.anchor;
  if(!item.locked){
    const scale=priceTV.chart.timeScale();
    const logical=scale.coordinateToLogical(point.x);
    const price=priceTV.series.coordinateToPrice(point.y);
    if(logical!==null&&price!==null){
      chartDrawings.drag={pointerId:event.pointerId,index,anchor,logical,price,original:structuredClone(item),moved:false};
      overlay.setPointerCapture(event.pointerId);
    }
  }
  selectDrawingObject(index);
  event.preventDefault();
  return true;
}

function moveDrawingObject(event,point){
  const drag=chartDrawings.drag;
  if(!drag||event.pointerId!==drag.pointerId)return false;
  const item=chartDrawings.items[drag.index],scale=priceTV.chart.timeScale();
  const price=priceTV.series.coordinateToPrice(point.y),logical=scale.coordinateToLogical(point.x);
  if(price===null||logical===null)return true;
  const priceDelta=price-drag.price;
  if(drag.anchor){
    const time=scale.coordinateToTime(point.x);
    const candidate={time:item.type==='level'?item.first.time:time,price};
    if(candidate.time===null)return true;
    const points=drawingAnchorKeys(item.type).map(key=>key===drag.anchor?candidate:item[key]);
    if(!validDrawingAnchors(item.type,points))return true;
    item[drag.anchor]=candidate;
  }else if(item.type==='level'){
    item.first={...drag.original.first,price:drag.original.first.price+priceDelta};
  }else{
    const bars=chartView().candles;
    const shift=Math.round(logical-drag.logical);
    const shiftPoint=anchor=>{
      const origin=scale.timeToIndex(anchor.time,true);
      if(origin===null)return null;
      const coordinate=scale.logicalToCoordinate(origin+shift);
      const time=coordinate===null?null:scale.coordinateToTime(coordinate);
      if(time===null||time<bars[0]?.t||time>bars.at(-1)?.t)return null;
      return {time:shift===0?anchor.time:time,price:anchor.price+(item.type==='cycles'?0:priceDelta)};
    };
    const keys=drawingAnchorKeys(item.type),points=keys.map(key=>shiftPoint(drag.original[key]));
    if(points.some(point=>!point)||!validDrawingAnchors(item.type,points))return true;
    for(const [index,key] of keys.entries())item[key]=points[index];
  }
  drag.moved=true;
  updateTradingZones();
  return true;
}

function finishDrawingObjectDrag(event,cancelled){
  const drag=chartDrawings.drag;
  if(!drag||event.pointerId!==drag.pointerId)return false;
  chartDrawings.drag=null;
  if(drag.moved&&cancelled){
    chartDrawings.items[drag.index]=drag.original;
    updateTradingZones();
  }else if(drag.moved)saveTradingDrawings();
  return true;
}

function fibonacciPrices(first,second){
  return fibonacciRatios.map(ratio=>({ratio,price:second+(first-second)*ratio}));
}

function fibonacciTimes(first,second){
  const start=Math.min(first,second),step=Math.abs(second-first);
  return fibonacciCycles.map(cycle=>({cycle,time:start+step*cycle}));
}

function updateDrawingControls(){
  const select=$('chartDrawingTool'),saved=$('chartSavedDrawing'),hint=$('chartDrawingHint');
  const selection=chartDrawings.selected;
  saved.replaceChildren(...chartDrawings.items.map((item,index)=>{
    const label=item.type==='level'?priceNum(item.first.price):utc(item.first.time)+' UTC';
    return new Option(`${index+1}. ${drawingNames[item.type]} · ${label}`,String(index));
  }));
  saved.prepend(new Option('Выберите объект',''));
  saved.value=chartDrawings.items[selection]?String(selection):'';
  updateDrawingObjectTools();
  $('chartDrawingSaved').classList.toggle('hidden',!chartDrawings.items.length);
  const count=select.value?drawingAnchorKeys(select.value).length:0;
  const stage=['long','short'].includes(select.value)?['Вход','Цель','Стоп'][chartDrawings.pending.length]:null;
  hint.textContent=count?`${stage||'Точка '+(chartDrawings.pending.length+1)+' из '+count}. Esc отменяет рисование.`:'';
  hint.classList.toggle('hidden',!select.value);
  const rail=$('chartDrawingControls');
  for(const button of rail.querySelectorAll('[data-drawing]')){
    button.setAttribute('aria-pressed',String(button.dataset.drawing===select.value));
  }
  for(const group of rail.querySelectorAll('details')){
    group.classList.toggle('tool-active',Boolean(select.value)&&Boolean(group.querySelector('[aria-pressed="true"]')));
  }
}

function loadTradingDrawings(){
  const profile=state.profile;
  if(!profile)return;
  const key=`spotgrid-drawings-${profile.venue}-${profile.symbol}`;
  if(key===chartDrawings.key)return;
  chartDrawings.key=key;
  chartDrawings.selected=null;
  chartDrawings.drag=null;
  chartDrawings.items=[];
  try{
    const stored=JSON.parse(localStorage.getItem(key)||'[]');
    const validPoint=point=>Number.isFinite(point?.time)&&Number.isFinite(point?.price);
    if(Array.isArray(stored)){
      chartDrawings.items=stored.filter(item=>Object.hasOwn(drawingNames,item?.type)&&drawingAnchorKeys(item.type).every(key=>validPoint(item[key]))).slice(0,100);
    }
  }catch{/* A missing or invalid preference starts with an empty chart. */}
  cancelTradingDrawing();
}

function saveTradingDrawings(){
  try{localStorage.setItem(chartDrawings.key,JSON.stringify(chartDrawings.items));}
  catch{toast('Разметка доступна в этой вкладке. Браузер не сохранил её для следующего открытия.');}
  updateDrawingControls();
  updateTradingZones();
}

function cancelTradingDrawing(){
  const select=$('chartDrawingTool');
  if(!select)return;
  const active=Boolean(select.value);
  select.value='';
  chartDrawings.pending=[];
  updateDrawingControls();
  if(active)updateTradingZones();
}

function bindTradingDrawings(){
  const select=$('chartDrawingTool');
  const rail=$('chartDrawingControls');
  rail.classList.remove('hidden');
  appendDrawingMenu();
  const groups=[...rail.querySelectorAll('details')];
  const closeMenus=except=>{
    for(const group of groups)if(group!==except)group.open=false;
  };
  for(const group of groups){
    group.addEventListener('toggle',()=>{if(group.open)closeMenus(group);});
  }
  for(const button of rail.querySelectorAll('[data-drawing]')){
    button.onclick=()=>{
      closeMenus();
      if(!button.dataset.drawing&&priceTV.measuring)setTradingMeasure(false);
      if(!button.dataset.drawing&&zoneDrawing)zoneDrawState(false);
      select.value=button.dataset.drawing;
      select.onchange();
      $('priceChart').focus({preventScroll:true});
    };
  }
  document.addEventListener('pointerdown',event=>{if(!rail.contains(event.target))closeMenus();});
  rail.addEventListener('keydown',event=>{
    if(event.key!=='Escape')return;
    const opened=groups.find(group=>group.open);
    closeMenus();
    if(opened)opened.querySelector('summary').focus();
    else cancelTradingDrawing();
  });
  select.onchange=()=>{
    const type=select.value;
    chartDrawings.pending=[];
    if(type){
      if(priceTV.measuring)setTradingMeasure(false);
      if(zoneDrawing)zoneDrawState(false);
      select.value=type;
      $('priceChart').focus({preventScroll:true});
    }
    updateDrawingControls();
    updateTradingZones();
  };
  $('deleteChartDrawing').onclick=()=>{
    const index=chartDrawings.selected;
    if(!chartDrawings.items[index])return;
    chartDrawings.items.splice(index,1);
    chartDrawings.selected=null;
    saveTradingDrawings();
  };
  $('chartSavedDrawing').onchange=event=>selectDrawingObject(event.target.value===''?null:Number(event.target.value));
  const changeStyle=(key,value)=>{
    const item=chartDrawings.items[chartDrawings.selected];
    if(!item)return;
    item[key]=value;
    saveTradingDrawings();
  };
  $('drawingColor').onchange=event=>changeStyle('color',event.target.value);
  $('drawingWidth').onchange=event=>changeStyle('width',Number(event.target.value));
  $('drawingStyle').onchange=event=>changeStyle('style',event.target.value);
  $('toggleDrawingLock').onclick=()=>changeStyle('locked',!chartDrawings.items[chartDrawings.selected]?.locked);
}

function acceptTradingDrawing(point){
  const type=$('chartDrawingTool').value;
  if(!type)return false;
  const time=priceTV.chart.timeScale().coordinateToTime(point.x);
  const price=priceTV.series.coordinateToPrice(point.y);
  if(!Number.isFinite(time)||!Number.isFinite(price))return true;
  const points=[...chartDrawings.pending,{time,price}],keys=drawingAnchorKeys(type);
  if(!validDrawingAnchors(type,points)){
    toast(['long','short'].includes(type)?'Цель и стоп должны быть по разные стороны от входа с учётом направления позиции.':'Выберите опорную точку с другой ценой или временем.');
    return true;
  }
  if(points.length<keys.length){
    chartDrawings.pending=points;
    updateDrawingControls();
    updateTradingZones();
    return true;
  }
  if(chartDrawings.items.length>=100){toast('Удалите одну из 100 сохранённых разметок.');return true;}
  chartDrawings.items.push({type,...Object.fromEntries(keys.map((key,index)=>[key,points[index]]))});
  cancelTradingDrawing();
  chartDrawings.selected=chartDrawings.items.length-1;
  saveTradingDrawings();
  return true;
}

function drawingTimeCoordinate(scale,bars,time){
  const exact=scale.timeToCoordinate(time);
  if(exact!==null)return exact;
  if(!bars.length)return null;
  const index=tradingLowerBound(bars,time);
  const left=bars[index-1],right=bars[index];
  if(left&&right){
    const from=scale.timeToCoordinate(left.t),to=scale.timeToCoordinate(right.t);
    if(from!==null&&to!==null)return from+(to-from)*(time-left.t)/(right.t-left.t);
  }
  const edge=left||right;
  const origin=scale.timeToCoordinate(edge.t);
  return origin===null?null:origin+(time-edge.t)/edge.seconds*scale.options().barSpacing;
}

function renderTradingDrawings(add,width,height){
  const p=priceTV,scale=p.chart.timeScale(),bars=chartView()?.candles||[];
  const x=time=>drawingTimeCoordinate(scale,bars,time);
  const y=price=>p.series.priceToCoordinate(price);
  const canEdit=!$('chartDrawingTool').value&&!zoneDrawing&&!p.measuring;
  const selected=chartDrawings.selected;
  const handles=[];
  const label=(value,left,top,color)=>{
    add('text',{x:left,y:top,fill:color,stroke:css('--chart'),'stroke-width':3,'paint-order':'stroke','font-size':11}).textContent=value;
  };

  for(const [index,item] of chartDrawings.items.entries()){
    const {first,second,type}=item;
    const {color,width:weight,style}=drawingAppearance(item);
    const line=(x1,y1,x2,y2)=>{
      if(![x1,y1,x2,y2].every(Number.isFinite))return;
      if(Math.max(x1,x2)<0||Math.min(x1,x2)>width||Math.max(y1,y2)<0||Math.min(y1,y2)>height)return;
      add('line',{x1,y1,x2,y2,stroke:color,'stroke-width':weight,'stroke-dasharray':drawingDashes[style]});
      if(canEdit){
        const hit=add('line',{x1,y1,x2,y2,stroke:'transparent','stroke-width':Math.max(12,weight+6),'data-drawing-index':index});
        hit.style.pointerEvents='stroke';
        hit.style.cursor=item.locked?'pointer':'move';
      }
    };
    if(index===selected&&canEdit){
      for(const anchor of drawingAnchorKeys(type)){
        const point=item[anchor];
        if(!point)continue;
        const left=type==='level'?Math.min(18,width/2):x(point.time);
        const top=type==='cycles'?Math.min(18,height/2):y(point.price);
        if(left===null||top===null||left<0||left>width||top<0||top>height)continue;
        const handle=add('circle',{cx:left,cy:top,r:5,fill:css('--chart'),stroke:color,'stroke-width':2,'data-drawing-index':index,'data-anchor':anchor});
        if(!item.locked){
          handle.style.pointerEvents='all';
          handle.style.cursor='grab';
          // Place handles above the hit areas after all lines have been drawn.
          handles.push(handle);
        }
      }
    }
    if(Object.hasOwn(extraDrawings,type)){
      renderExtraDrawing(item,{x,y,line,width,height,bars,range:scale.getVisibleRange(),
        label:(text,left,top)=>{if(left>=0&&left<width&&top>=0&&top<=height)label(text,left,top,color);}});
      continue;
    }
    if(type==='cycles'){
      for(const mark of fibonacciTimes(first.time,second.time)){
        const position=x(mark.time);
        if(position===null||position<0||position>width)continue;
        line(position,0,position,height);
        label(String(mark.cycle),position+3,height-9,color);
      }
      continue;
    }
    if(type==='level'||type==='fibonacci'){
      const levels=type==='level'?[{ratio:null,price:first.price}]:fibonacciPrices(first.price,second.price);
      const origin=type==='level'?0:x(Math.min(first.time,second.time));
      if(origin===null||origin>=width)continue;
      for(const level of levels){
        const position=y(level.price);
        if(position===null||position<0||position>height)continue;
        line(Math.max(0,origin),position,width,position);
        const text=level.ratio===null?priceNum(level.price):`${num(level.ratio*100,1)}% · ${priceNum(level.price)}`;
        label(text,Math.max(4,Math.min(width-115,origin+5)),Math.max(12,position-4),color);
      }
      continue;
    }
    const left=first.time<second.time?first:second,right=left===first?second:first;
    const x1=x(left.time),x2=x(right.time),y1=y(left.price),y2=y(right.price);
    if([x1,x2,y1,y2].some(value=>value===null)||x1>=width||x1===x2)continue;
    const slope=(y2-y1)/(x2-x1),start=Math.max(0,x1);
    line(start,y1+slope*(start-x1),width,y1+slope*(width-x1));
    if(x1>=0&&y1>=0&&y1<=height)label(drawingNames[type],x1+5,Math.max(12,y1-5),color);
  }
  for(const handle of handles)p.overlay.appendChild(handle);
  for(const point of chartDrawings.pending){
    const left=x(point.time),top=y(point.price);
    if(left!==null&&top!==null)add('circle',{cx:left,cy:top,r:4,fill:css('--accent')});
  }
}

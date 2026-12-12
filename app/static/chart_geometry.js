'use strict';

const extraDrawingGroups=[
  ['Линии и уровни','icon-trend',[
    ['segment','Трендовая линия',2],['ray','Луч',2],['info','Информационная линия',2],
    ['extended','Продлённая линия',2],['angle','Угол тренда',2],['horizontalRay','Горизонтальный луч',1],
    ['vertical','Вертикальная линия',1],['crossline','Перекрестие',1],['arrow','Стрелка',2],
    ['arrowUp','Стрелка вверх',1],['arrowDown','Стрелка вниз',1],
  ]],
  ['Каналы и вилы','icon-trend',[
    ['parallel','Параллельный канал',3],['flat','Канал с плоской границей',3],['disjoint','Непараллельный канал',4],
    ['pitchfork','Вилы Эндрюса',3],['schiff','Вилы Шиффа',3],
    ['modifiedSchiff','Модифицированные вилы Шиффа',3],['insideFork','Внутренние вилы',3],
  ]],
  ['Фибоначчи и Ганн','icon-fib',[
    ['fibExtension','Расширение Фибоначчи',3],['fibChannel','Канал Фибоначчи',3],
    ['fibTrendTime','Трендовое время Фибоначчи',3],['fibFan','Веер Фибоначчи',2],
    ['gannBox','Прямоугольник Ганна',2],['gannFan','Веер Ганна',2],
  ]],
  ['Фигуры и волны','icon-trend',[
    ['xabcd','Фигура XABCD',5,'X A B C D'],['cypher','Фигура Cypher',5,'X A B C D'],
    ['headShoulders','Голова и плечи',5,'ЛП  Н  Г  Н  ПП'],['abcd','Фигура ABCD',4,'A B C D'],
    ['triangle','Треугольник',3,'A B C'],['threeDrives','Три движения',6,'0 1 A 2 B 3'],
    ['impulse','Импульс Эллиотта',6,'0 1 2 3 4 5'],['correction','Коррекция Эллиотта',4,'0 A B C'],
    ['elliottTriangle','Треугольник Эллиотта',6,'0 A B C D E'],
    ['doubleWave','Двойная комбинация Эллиотта',4,'0 W X Y'],['tripleWave','Тройная комбинация Эллиотта',6,'0 W X Y X Z'],
  ]],
  ['Циклы и позиции','icon-cycles',[
    ['cyclic','Циклические линии',2],['timeCycles','Временные циклы',2],['sine','Синусоида',2],
    ['long','Длинная позиция',3],['short','Короткая позиция',3],['vwap','Привязанный VWAP',1],
  ]],
];

const extraDrawings=Object.fromEntries(extraDrawingGroups.flatMap(([, ,items])=>
  items.map(([type,name,count,labels])=>[type,{name,count,labels}])));

function drawingAnchorKeys(type){
  const count=extraDrawings[type]?.count||(type==='level'?1:2);
  return ['first','second','third','fourth','fifth','sixth'].slice(0,count);
}

function validDrawingAnchors(type,points){
  if(points.length<2)return true;
  const [a,b,c]=points;
  if(type==='long'||type==='short'){
    const direction=type==='long'?1:-1;
    return (!b||direction*(b.price-a.price)>0)&&(!c||direction*(a.price-c.price)>0);
  }
  if(type==='fibonacci')return a.price!==b.price;
  return !['support','resistance','cycles','parallel','fibChannel','fibFan','gannFan','fibTrendTime','cyclic','timeCycles','sine'].includes(type)||a.time!==b.time;
}

function appendDrawingMenu(){
  const rail=$('chartDrawingControls'),select=$('chartDrawingTool');
  for(const [title,icon,items] of extraDrawingGroups){
    const existing=Array.from(rail.querySelectorAll('summary')).find(node=>node.getAttribute('aria-label')===title)?.parentElement;
    const group=existing||document.createElement('details');
    let flyout=group.querySelector('.drawing-flyout');
    if(!flyout){
      group.className='drawing-group';
      const summary=document.createElement('summary');
      summary.className='drawing-button';
      summary.setAttribute('aria-label',title);
      summary.title=title;
      const glyph=document.createElement('span');
      glyph.className='drawing-icon '+icon;
      glyph.setAttribute('aria-hidden','true');
      summary.append(glyph);
      flyout=document.createElement('div');
      flyout.className='drawing-flyout';
      group.append(summary,flyout);
      rail.insertBefore(group,$('chartMeasure'));
    }
    for(const [type,name,count] of items){
      select.add(new Option(name,type));
      const button=document.createElement('button');
      button.type='button';
      button.dataset.drawing=type;
      button.textContent=name;
      button.title=type==='vwap'?'Приближение по типичной цене свечи и её объёму':count+' опорных точки';
      flyout.append(button);
    }
  }
}

function anchoredVwap(bars,start){
  const result=[];
  let turnover=0,volume=0;
  for(let index=tradingLowerBound(bars,start);index<bars.length;index++){
    const bar=bars[index],amount=Number(bar.volume);
    if(!Number.isFinite(amount)||amount<=0)continue;
    turnover+=(bar.high+bar.low+bar.close)/3*amount;
    volume+=amount;
    result.push({time:bar.t,price:turnover/volume});
  }
  return result;
}

const drawingVwapCache=new WeakMap();

function renderExtraDrawing(item,ctx){
  const {type}=item;
  const {x,y,line,label,width,height,bars,range}=ctx;
  const points=drawingAnchorKeys(type).map(key=>item[key]);
  const [a,b,c,d]=points.map(p=>({x:x(p.time),y:y(p.price)}));
  if(a.x===null||a.y===null)return;
  const segment=(p,q)=>line(p.x,p.y,q.x,q.y);
  const project=(p,q,from,to)=>{
    if(q.x===p.x){line(p.x,0,p.x,height);return;}
    const slope=(q.y-p.y)/(q.x-p.x);
    line(from,p.y+slope*(from-p.x),to,p.y+slope*(to-p.x));
  };
  const periodic=(marks)=>{
    for(const {time,cycle} of marks){
      const position=x(time);
      if(position===null||position<0||position>width)continue;
      line(position,0,position,height);
      label(String(cycle),position+3,height-8);
    }
  };
  if(type==='vwap'){
    let cached=drawingVwapCache.get(item);
    if(cached?.bars!==bars||cached.start!==item.first.time){
      cached={bars,start:item.first.time,rows:anchoredVwap(bars,item.first.time)};
      drawingVwapCache.set(item,cached);
    }
    if(!range)return;
    const first=Math.max(0,tradingLowerBound(cached.rows,Number(range.from),'time')-1);
    const last=Math.min(cached.rows.length,tradingLowerBound(cached.rows,Number(range.to)+1,'time')+1);
    const step=Math.max(1,Math.ceil((last-first)/Math.max(1,width)));
    for(let i=first;i+1<last;i+=step){
      const p=cached.rows[i],q=cached.rows[Math.min(last-1,i+step)];
      line(x(p.time),y(p.price),x(q.time),y(q.price));
    }
    return;
  }
  if(type==='vertical'||type==='crossline')line(a.x,0,a.x,height);
  if(type==='crossline'||type==='horizontalRay')line(type==='crossline'?0:a.x,a.y,width,a.y);
  if(type==='arrowUp'||type==='arrowDown'){
    const delta=type==='arrowUp'?12:-12;
    line(a.x,a.y+delta,a.x,a.y);
    line(a.x-5,a.y+delta/2,a.x,a.y);
    line(a.x+5,a.y+delta/2,a.x,a.y);
  }
  if(!b)return;
  if(b.x===null||b.y===null)return;
  if(['segment','info','angle','arrow'].includes(type)){
    segment(a,b);
    if(type==='info')label(`${num((points[1].price/points[0].price-1)*100,2)}% · ${num(Math.abs(points[1].time-points[0].time)/3600,2)} ч`,b.x+5,b.y-4);
    if(type==='angle')label(`${num(Math.atan2(a.y-b.y,Math.abs(b.x-a.x))*180/Math.PI,1)}° · экран`,b.x+5,b.y-4);
    if(type==='arrow'){
      const angle=Math.atan2(b.y-a.y,b.x-a.x);
      for(const offset of [-.55,.55])line(b.x,b.y,b.x-12*Math.cos(angle+offset),b.y-12*Math.sin(angle+offset));
    }
  }
  if(type==='ray'||type==='extended')project(a,b,type==='extended'?0:a.x,type==='extended'||b.x>=a.x?width:0);
  if(type==='cyclic'||type==='timeCycles'||type==='sine'){
    const left=Math.min(a.x,b.x),step=Math.abs(b.x-a.x);
    if(step<2)return;
    if(type==='cyclic'){
      for(let position=left+Math.max(0,Math.ceil(-left/step))*step;position<=width;position+=step)line(position,0,position,height);
    }else{
      const sample=Math.max(2,step/30);
      const value=position=>{
        const fraction=(position-left)/step;
        return type==='sine'?(a.y+b.y)/2+(a.y-b.y)/2*Math.cos(Math.PI*2*fraction)
          :a.y-Math.min(step/3,35)*Math.sin(Math.PI*(fraction-Math.floor(fraction)));
      };
      for(let position=Math.max(0,left);position+sample<=width;position+=sample)line(position,value(position),position+sample,value(position+sample));
    }
  }
  if(type==='fibFan'||type==='gannFan'){
    const ratios=type==='fibFan'?[.382,.5,.618,.786,1]:[.125,.25,.5,1,2,4,8];
    for(const ratio of ratios)project(a,{x:b.x,y:a.y+(b.y-a.y)*ratio},a.x,b.x>=a.x?width:0);
  }
  if(type==='gannBox'){
    for(const ratio of [0,.25,.5,.75,1]){
      const X=a.x+(b.x-a.x)*ratio,Y=a.y+(b.y-a.y)*ratio;
      line(X,a.y,X,b.y);line(a.x,Y,b.x,Y);
    }
    line(a.x,a.y,b.x,b.y);line(a.x,b.y,b.x,a.y);
  }
  const labels=extraDrawings[type].labels;
  if(labels){
    const coords=points.map(point=>({x:x(point.time),y:y(point.price)}));
    for(const [i,mark] of labels.split(/\s+/).entries()){
      if(i>0)segment(coords[i-1],coords[i]);
      label(mark,coords[i].x+4,coords[i].y-5);
    }
    if(type==='triangle')segment(coords.at(-1),coords[0]);
    if(type==='headShoulders')segment(coords[1],coords[3]);
  }
  if(!c||c.x===null||c.y===null)return;
  if(type==='fibTrendTime'){
    const step=Math.abs(points[1].time-points[0].time);
    periodic(fibonacciCycles.map(cycle=>({cycle,time:points[2].time+cycle*step})));
  }
  if(type==='fibExtension'){
    for(const ratio of [.382,.618,1,1.272,1.618,2.618]){
      const price=points[2].price+(points[1].price-points[0].price)*ratio,position=y(price);
      line(Math.max(0,c.x),position,width,position);
      label(`${num(ratio*100,1)}% · ${priceNum(price)}`,Math.max(4,c.x+4),position-4);
    }
  }
  if(type==='parallel'||type==='fibChannel'){
    const offset=c.y-a.y-(b.y-a.y)*(c.x-a.x)/(b.x-a.x);
    if(!Number.isFinite(offset))return;
    for(const ratio of type==='parallel'?[0,1]:[0,.382,.618,1,1.618]){
      project({x:a.x,y:a.y+offset*ratio},{x:b.x,y:b.y+offset*ratio},Math.min(a.x,b.x),width);
    }
  }
  if(type==='flat'){segment(a,b);line(a.x,c.y,b.x,c.y);}
  if(type==='disjoint'&&d){segment(a,b);segment(c,d);}
  if(['pitchfork','schiff','modifiedSchiff','insideFork'].includes(type)){
    const middle={x:(b.x+c.x)/2,y:(b.y+c.y)/2};
    const origin=type==='schiff'?{x:a.x,y:(a.y+b.y)/2}:type==='modifiedSchiff'?{x:(a.x+b.x)/2,y:(a.y+b.y)/2}
      :type==='insideFork'?{x:(a.x+b.x)/2,y:(a.y+b.y)/2}:a;
    const delta={x:middle.x-origin.x,y:middle.y-origin.y};
    for(const point of [origin,b,c]){
      const start=type==='insideFork'&&point!==origin?{x:(point.x+middle.x)/2,y:(point.y+middle.y)/2}:point;
      project(start,{x:start.x+delta.x,y:start.y+delta.y},start.x,delta.x>=0?width:0);
    }
  }
  if(type==='long'||type==='short'){
    for(const [point,text] of [[a,'Вход'],[b,'Цель'],[c,'Стоп']]){
      line(a.x,point.y,width,point.y);
      label(text+' · '+priceNum(points[[a,b,c].indexOf(point)].price),a.x+5,point.y-4);
    }
    label('Прибыль / риск '+num(Math.abs((points[1].price-points[0].price)/(points[2].price-points[0].price)),2),a.x+5,a.y+14);
  }
}

const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const test=require('node:test');
const source=fs.readFileSync(path.join(__dirname,'..','app','static','compute.js'),'utf8');
const context={document:{addEventListener(){}}};
vm.createContext(context);vm.runInContext(source,context);

test('monitor distinguishes actual local workers from configured but unstarted slots',()=>{
  const data={local:{recommended_workers:2,hardware:{}},nodes:[],monitor:null};
  const groups=context.computeMonitorGroups(data);
  assert.equal(groups.length,1);
  assert.equal(groups[0].workers.length,2);
  assert.equal(groups[0].workers[0].state,'not_started');
  assert.equal(groups[0].workers[0].pid,null);
});

test('live worker counts and CPU come from measured snapshots, not configured capacity',()=>{
  const data={local:{recommended_workers:8,hardware:{}},nodes:[],monitor:{job_status:'running',execution:{mode:'local',capacity:2,
    workers:[{slot:1,pid:101,state:'running',cpu_pct:65,progress_pct:37,age_seconds:.2},{slot:2,pid:102,state:'idle',cpu_pct:null}]}}};
  const groups=context.computeMonitorGroups(data);
  assert.equal(groups[0].capacity,2);
  assert.equal(groups[0].busy,1);
  const display=context.computeWorkerDisplay(groups[0].workers[0],groups[0]);
  assert.equal(display.cpu,65);
  assert.equal(display.progress,37);
  assert.equal(display.label,'Вычисляет');
});

test('stale or disconnected workers never present an old CPU sample as current',()=>{
  const worker={state:'running',cpu_pct:99,progress_pct:50,age_seconds:15};
  const stale=context.computeWorkerDisplay(worker,{state:'running',active:true});
  assert.equal(stale.cpu,null);
  assert.equal(stale.stale,true);
  assert.equal(stale.label,'Нет свежих данных');
  const offline=context.computeWorkerDisplay(worker,{state:'offline',active:true});
  assert.equal(offline.label,'Нет связи');
});

test('finished research remains a final snapshot, with no busy slots',()=>{
  const data={local:{recommended_workers:2,hardware:{}},nodes:[],monitor:{job_status:'done',execution:{mode:'local',capacity:1,
    workers:[{slot:1,pid:101,state:'stopped',assigned:3,completed:3,elapsed_seconds:2}]}}};
  const group=context.computeMonitorGroups(data)[0];
  assert.equal(group.active,false);
  assert.equal(group.busy,0);
  assert.equal(group.workers[0].completed,3);
});

test('a stalled monitor request hides stale CPU and releases polling for a retry',async()=>{
  const timers=[];const cpu={textContent:'99%'};const classes=new Set();
  const nodes={computeMonitorState:{textContent:''},computeMonitor:{classList:{add(name){classes.add(name)}},querySelectorAll(selector){return selector==='.worker-cpu'?[cpu]:[]}}};
  const local={AbortController,document:{hidden:false,addEventListener(){}},state:{tab:'compute'},$:id=>nodes[id],
    setTimeout(callback,ms){const timer={callback,ms};timers.push(timer);return timer;},clearTimeout(){},
    fetch(_url,options){return new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(new Error('timeout'))));}};
  vm.createContext(local);vm.runInContext(source,local);
  const pending=local.loadCompute();
  const deadline=timers.find(t=>t.ms===4000);
  assert.ok(deadline,'monitor request needs a deadline');deadline.callback();
  await pending;
  assert.equal(cpu.textContent,'—');assert.equal(classes.has('is-stale'),true);
  assert.equal(vm.runInContext('computeLoading',local),false);
  assert.ok(timers.some(t=>t.ms===2000),'polling must retry after failure');
});

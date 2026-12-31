'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const state = {config:null, csrf:null, plan:null, selection:null, session:null, busy:false, polling:false, connected:false, lastSeen:0, push:{}, registration:null, signature:null};
  const defaults = {home:{origin:'16189',origin_name:'Information Technology',destination:'42171',destination_name:'Signature Pk Condo'},school:{origin:'42161',origin_name:'Blk 18',destination:'16159',destination_name:'Coll of Design & Engrg'}};
  const node = (tag, text, cls) => { const e=document.createElement(tag); if(text!==undefined)e.textContent=String(text); if(cls)e.className=cls; return e; };
  const finite = v => typeof v==='number' && Number.isFinite(v);
  const minutes = v => finite(v) ? `${v.toFixed(1)} 分钟` : '未知';
  const stamp = v => { if(!v)return '未提供'; const d=new Date(v); return Number.isNaN(d.getTime())?'未知':d.toLocaleString('zh-CN',{timeZone:'Asia/Singapore',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}); };
  const shortTime = v => { const d=new Date(v); return !v || Number.isNaN(d.getTime())?'—':d.toLocaleTimeString('zh-CN',{timeZone:'Asia/Singapore',hour:'2-digit',minute:'2-digit',hour12:false}); };
  const service = v => String(v || '未知服务').split('-D')[0];
  const stopLabel = (name, id) => `${name || '站名未知'}（${id || '未知站号'}）`;
  function error(message) { $('error').textContent=message || ''; $('error').hidden=!message; }
  function setConnection(ok) { state.connected=ok; if(ok)state.lastSeen=Date.now(); paintConnection(); updateControls(); }
  function paintConnection() { const stale=!state.connected || !state.lastSeen || Date.now()-state.lastSeen>15000; $('connection').textContent=stale?`连接中断或状态过期${state.lastSeen?' · 最后同步 '+shortTime(state.lastSeen):''}；请勿依赖旧提醒`:`已连接后端 · ${shortTime(state.lastSeen)} 同步 · 新加坡时间`; $('connection').parentElement.classList.toggle('stale',stale); }
  async function api(path, body) {
    const controller=new AbortController(); const timer=setTimeout(()=>controller.abort(),body===undefined?30000:120000);
    try {
      const response=await fetch(path,{method:body===undefined?'GET':'POST',credentials:'same-origin',cache:'no-store',headers:body===undefined?{}:{'Content-Type':'application/json',...(state.csrf?{'X-CSRF-Token':state.csrf}:{})},body:body===undefined?undefined:JSON.stringify(body),signal:controller.signal});
      let data; try {data=await response.json();} catch {throw new Error('后端返回了无法读取的响应。');}
      if(!response.ok){const e=new Error(data.error || `请求失败（${response.status}）`);e.status=response.status;throw e;}
      if(data.ok===false)throw new Error(data.error || data.message || '后端未完成本次操作，请检查配置和状态。');
      return data;
    } finally {clearTimeout(timer);}
  }
  async function run(label, task) {
    if(state.busy)return;
    state.busy=true; $('busy').textContent=label; error(''); updateControls();
    try {await task();}
    catch(e){error(e.name==='AbortError'?'请求超时，操作结果尚未确认。请重新连接核对状态，不要重复点击。':e.message);if(!e.status || e.status===401 || e.status===403)setConnection(false);if(e.status===401){$('login').hidden=false;$('workspace').hidden=true;state.csrf=null;}}
    finally {state.busy=false;$('busy').textContent='';updateControls();}
  }
  function updateControls() {
    const unavailable=state.busy || !state.connected || !state.csrf;
    document.querySelectorAll('button').forEach(b=>{b.disabled=state.busy;});
    document.querySelectorAll('#workspace button').forEach(b=>{b.disabled=unavailable || b.dataset.blocked==='true';});
    document.querySelectorAll('#workspace input,#workspace select').forEach(e=>{e.disabled=unavailable;});
    $('consent').disabled=unavailable || !state.config?.key_present;
    if(!$('consent').checked)$('start').textContent='开始行程 · 仅模型提醒';else $('start').textContent='开始行程 · 授权后台 ETA';
    $('start').disabled=unavailable || !state.selection || !!state.session;
    const s=state.session;
    $('pause').disabled=unavailable || !s;
    $('stop').disabled=unavailable || !s;
    $('push-enable').disabled=unavailable || !state.push.configured || !state.push.public_key || !window.isSecureContext || !('Notification' in window) || !('PushManager' in window) || !state.registration;
    $('push-test').disabled=unavailable || !state.push.subscribed;
    $('push-disable').disabled=unavailable || (!state.push.subscribed && !state.registration);
  }
  function caseStops() {
    const c=state.config?.cases?.find(c=>c.id===$('case').value) || defaults[$('case').value];
    $('stops').replaceChildren();
    for(const [title,name,id] of [['起点',c.origin_name,c.origin],['终点',c.destination_name,c.destination]]){const p=node('p',name);p.append(node('small',`${title} / ${id}`));$('stops').append(p);}
  }
  function clearPlan(){state.plan=null;state.selection=null;$('results').hidden=true;$('start-panel').hidden=true;$('routes').replaceChildren();}
  function chips(services) { const wrap=node('span',undefined,'services');(services || []).forEach((s,i)=>{if(i)wrap.append(node('span','→','arrow'));wrap.append(node('span',service(s),'service'));});return wrap; }
  function metrics(target, entries) { target.replaceChildren(); for(const [label,value] of entries){const div=node('div');div.append(node('dt',label),node('dd',value));target.append(div);} }
  function routeDetails(row) {
    const d=node('details');d.append(node('summary','查看换乘站与估时依据'));
    const m=node('dl',undefined,'metrics');metrics(m,[['乘车',minutes(row.ride_minutes)],['等待',minutes(row.wait_minutes)],['换乘缓冲',minutes(row.buffer_minutes)],['上车延误',minutes(row.delay_minutes)],['换乘次数',row.transfers ?? '未知'],['预计到达',stamp(row.estimated_arrival_at)]]);d.append(m);
    const list=node('ol',undefined,'legs');
    for(const leg of row.legs || []){
      const li=node('li');li.append(node('strong',`${service(leg.service_id)} · ${stopLabel(leg.board_name,leg.board_stop)} → ${stopLabel(leg.alight_name,leg.alight_stop)}`));
      const eta=leg.timing_source==='snapshot_eta';
      li.append(node('p',`乘车 ${minutes(leg.ride_minutes)} · 等待 ${minutes(leg.wait_minutes)} · 缓冲 ${minutes(leg.transfer_minutes)}`,'fine'));
      li.append(node('p',eta?`LTA ETA 快照预测 · ${leg.monitored===true?'已标记监测': '监测状态未确认'} · 快照年龄 ${finite(leg.snapshot_age_seconds)?Math.round(leg.snapshot_age_seconds)+' 秒':'未知'}`:'模型等待估计；不是实际班次。','fine'));
      li.append(node('p',`预计上车 ${stamp(leg.board_at)} · 历史运营状态 ${leg.operating_status || leg.window_status || '未提供，不能据此确认正在运营'}`,'fine'));
      list.append(li);
    }
    d.append(list,node('p',`路线 ${row.id} · ETA 支持 ${row.snapshot_boardings ?? 0} 段，模型等待 ${row.modeled_boardings ?? 0} 段。车程仍含模型假设，估时不代表赶车成功率。`,'fine'));
    return d;
  }
  function choosePlan(id,label) { state.selection=id; $('selection').textContent=`已选择 ${label} · ${id}`; $('start-panel').hidden=false;document.querySelectorAll('#routes .route').forEach(e=>e.classList.toggle('selected',e.contains(document.querySelector('#routes input:checked'))));updateControls(); }
  function routeCard(row, selectMode, variants=[]) {
    const article=node('article',undefined,'route');const top=node('div',undefined,'route-top');
    const label=node(selectMode==='plan'?'label':'div',undefined,'route-label');
    if(selectMode==='plan'){const radio=node('input');radio.type='radio';radio.name='original-route';radio.value=row.id;radio.setAttribute('aria-label',`选择 ${row.services.map(service).join(' → ')}，${minutes(row.estimated_total_minutes)}`);radio.addEventListener('change',()=>choosePlan(row.id,row.services.map(service).join(' → ')));label.append(radio);}
    label.append(chips(row.services)); const duration=node('span',finite(row.estimated_total_minutes)?row.estimated_total_minutes.toFixed(1):'—','duration');duration.append(node('small','分钟'));top.append(label,duration);article.append(top,node('p',`${row.transfers ?? '未知'} 次换乘 · ${stopLabel(row.origin_name,row.origin)} → ${stopLabel(row.destination_name,row.destination)}`,'fine'),routeDetails(row));
    if(selectMode==='plan' && variants.length){const d=node('details',undefined,'variant');d.append(node('summary',`其他换乘站变体（${variants.length}）`));for(const v of variants){if(v.id===row.id)continue;const l=node('label');const r=node('input');r.type='radio';r.name='original-route';r.value=v.id;r.addEventListener('change',()=>choosePlan(v.id,`${row.services.map(service).join(' → ')} / ${(v.transfers || []).join('、')}`));l.append(r,node('span',`${v.id} · ${minutes(v.total)} · ${(v.transfers || []).join(' → ') || '直达'}`));d.append(l);}article.append(d);}
    if(selectMode==='alternative'){const selected=state.session?.selected===row.id;const button=node('button',selected?'当前路线':'改选这条完整路线', 'secondary');button.dataset.blocked=String(selected || state.session?.paused || state.session?.phase!=='waiting');button.addEventListener('click',()=>act('choose',{route_id:row.id}));article.append(button);}
    return article;
  }
  function renderPlan(plan){state.plan=plan;state.selection=null;$('results').hidden=false;$('start-panel').hidden=true;$('routes').replaceChildren();$('plan-meta').textContent=`参考时刻 ${stamp(plan.decision_at)} · ${plan.candidate_count} 条候选 / ${plan.eligible_count} 条默认可用 · 展示 ${(plan.families || []).length} 个路线组合。估时含模型等待，不是实时导航。`;for(const family of plan.families || [])$('routes').append(routeCard(family.row,'plan',family.variants));if(!plan.families?.length)$('routes').append(node('p','当前没有默认可用参考路线。这可能与运营时段、模型约束或覆盖范围有关，不代表全网无路可走。','notice'));updateControls();$('results').scrollIntoView({block:'start',behavior:'auto'});}
  function actionButton(text,action,extra,blocked=false){const b=node('button',text,'full');b.dataset.blocked=String(blocked);b.addEventListener('click',()=>act(action,extra));return b;}
  function renderStatus(data){
    const hadSession=!!state.session;state.session=data.session;state.push=data.push || state.push;renderPush();setConnection(true);
    if(hadSession&&!data.session)clearPlan();
    const signature=JSON.stringify({session:data.session,events:data.events});if(state.signature===signature)return;state.signature=signature;
    const s=data.session;$('planning').hidden=!!s;$('journey').hidden=!s;
    $('events-panel').hidden=!(data.events || []).length;$('events').replaceChildren();for(const e of [...(data.events || [])].reverse()){const li=node('li');const t=node('time',shortTime(e.at));t.dateTime=e.at;li.append(t,node('span',e.message));$('events').append(li);}
    if(!s){updateControls();return;}
    $('phase').textContent=s.paused?'已暂停':s.phase==='onboard'?'乘车中 · 手动确认':'候车中';$('location').textContent=`${s.phase==='onboard'?'最近确认的上车站':'当前确认站点'}：${stopLabel(s.stop_name,s.stop)}`;
    $('warning').hidden=!s.warning;$('warning').textContent=s.warning || '';
    const focus=$('focus');focus.replaceChildren();$('actions').replaceChildren();
    if(s.phase==='onboard' && s.board_leg){const l=s.board_leg;focus.append(node('p',`ON BOARD / ${service(l.service_id)}`,'eyebrow'),node('h2',`计划在 ${stopLabel(l.alight_name,l.alight_stop)} 下车`),node('p',shortTime(s.estimated_alight_at),'time'),node('p','模型预计下车时刻。依据你确认上车的时间 + 模型车程，不是对实际车辆的跟踪。'));$('actions').append(actionButton(`我已在 ${stopLabel(l.alight_name,l.alight_stop)} 下车`,'alight',{stop:l.alight_stop},s.paused));}
    else {const row=s.selected_reference;const leg=row?.legs?.[0];focus.append(node('p','WAITING / 请核对站名与方向','eyebrow'));if(leg){focus.append(node('h2',`候乘 ${service(leg.service_id)} 路`),node('p',`在 ${stopLabel(leg.board_name,leg.board_stop)} 上车，前往 ${stopLabel(leg.alight_name,leg.alight_stop)}`),node('p',`本段等待参考 ${minutes(leg.wait_minutes)} · ${leg.timing_source==='snapshot_eta'?'ETA 快照预测':'模型估计'}`));$('actions').append(actionButton(`我已在 ${stopLabel(leg.board_name,leg.board_stop)} 坐上 ${service(leg.service_id)} 路`,'board',{},s.paused));focus.append(routeDetails(row));}else focus.append(node('h2','当前参考暂不可用'),node('p','可查看下方备选，或结束后重新规划；不表示公交停运。'));}
    $('pause').textContent=s.paused?'恢复检查与提醒':'暂停检查与提醒';
    metrics($('evidence'),[['数据方式',s.live?'已授权 LTA；缺失部分回退模型':'仅模型 · 未授权 LTA'],['上次参考计算',stamp(s.checked_at)],['LTA 请求次数',`${s.requests ?? 0} / 480`],['会话到期',stamp(s.expires_at)],['设备状态同步',stamp(data.server_at)],['提醒依据','手动上车 + 模型车程；无 GPS']]);
    $('alternatives-panel').hidden=s.phase!=='waiting';$('option-count').textContent=`${s.option_count ?? 0} 条 / 展示 ${(s.options || []).length} 条`;$('alternatives').replaceChildren();for(const row of s.options || [])$('alternatives').append(routeCard(row,'alternative'));
    $('suggestion').hidden=!s.suggestion || s.phase!=='waiting' || s.paused;$('suggestion').replaceChildren();if(s.suggestion){$('suggestion').append(node('strong',`备选估计可少约 ${s.suggestion.estimated_saving_minutes} 分钟`),node('p','依据：双方第一段上车使用新鲜且有监测标记的 ETA；后续等待和车程仍含模型假设。不是全程实时保证，请展开路线核对。'));const row=(s.options || []).find(r=>r.id===s.suggestion.route_id);if(row){$('suggestion').append(routeDetails(row),actionButton('确认改选这个备选','choose',{route_id:row.id},s.paused));}else $('suggestion').append(node('p','此建议不在当前返回列表中，请等待状态刷新。'));}
    updateControls();
  }
  async function act(action,extra={}){if(!state.session)return;const id=state.session.id;await run('正在更新行程状态…',async()=>{renderStatus(await api('/api/action',{session_id:id,action,...extra}));});}
  const pushLabels={not_configured:'后端未配置推送',configured:'后端已配置',ready:'推送已就绪',subscribed:'设备已订阅',unsubscribed:'未订阅',sent:'推送已提交，送达未确认',send_failed:'推送发送失败',failed:'推送失败',error:'推送异常',expired:'订阅已失效',disabled:'推送未启用',idle:'等待发送',not_subscribed:'设备未订阅',rate_limited:'暂受发送频率限制'};
  function renderPush(){const p=state.push;$('push-badge').textContent=p.subscribed?'已订阅':p.configured?'待启用':'未配置';$('push-state').textContent=`${p.configured?'后端已配置':'后端未配置'} · ${p.subscribed?'后端持有设备订阅（不代表当前设备已接收）':'尚未订阅'}${p.status?' · '+(pushLabels[p.status] || '后端状态：'+p.status):''}${p.warning?' · '+p.warning:''}`;updateControls();}
  async function setupWorker(){if(!('serviceWorker' in navigator)||!window.isSecureContext)return;try{state.registration=await navigator.serviceWorker.register('/sw.js',{scope:'/'});}catch{$('push-feedback').textContent='服务工作线程未就绪；请检查 HTTPS 与浏览器支持。';}updateControls();}
  async function bootstrap(){const config=await api('/api/config');state.config=config;state.csrf=config.csrf;state.push=config.push || {};$('login').hidden=true;$('workspace').hidden=false;$('key-state').textContent=config.key_present?'后端已配置 LTA 密钥。默认未授权，勾选后才会后台查询。':'后端未配置 LTA 密钥，仍可使用离线模型提醒。';if(!config.key_present)$('consent').checked=false;caseStops();renderStatus(await api('/api/status'));void setupWorker();}
  async function poll(){if(state.busy||state.polling||!state.csrf)return;state.polling=true;try{renderStatus(await api('/api/status'));}catch(e){setConnection(false);if(e.status===401){state.csrf=null;$('workspace').hidden=true;$('login').hidden=false;error(e.message);}}finally{state.polling=false;}}
  $('reconnect').addEventListener('click',()=>run('重新连接…',bootstrap));
  $('login-form').addEventListener('submit',e=>{e.preventDefault();void run('正在登录…',async()=>{const password=$('password').value;$('password').value='';await api('/api/login',{password});await bootstrap();});});
  $('case').addEventListener('change',()=>{clearPlan();caseStops();});
  $('apply-intent').addEventListener('click',()=>{const value=$('intent').value.trim();$('intent').value='';if(!['去学校','回家'].includes(value)){error('只接受“去学校”或“回家”，也可以直接选择上方案例。');return;}$('case').value=value==='去学校'?'school':'home';error('');clearPlan();caseStops();$('case').focus();});
  $('intent').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();$('apply-intent').click();}});
  $('plan-form').addEventListener('submit',e=>{e.preventDefault();void run('正在用本地路网查找候选，请稍候…',async()=>{clearPlan();renderPlan(await api('/api/plan',{case:$('case').value}));});});
  $('consent').addEventListener('change',updateControls);
  $('start').addEventListener('click',()=>run('正在开始行程…',async()=>{const live=$('consent').checked;const data=await api('/api/start',{plan_id:state.plan.plan_id,route_id:state.selection,live,consent:live});clearPlan();$('consent').checked=false;renderStatus(data);}));
  $('pause').addEventListener('click',()=>act(state.session?.paused?'resume':'pause'));
  $('stop').addEventListener('click',()=>act('stop'));
  $('push-enable').addEventListener('click',()=>{
    if(state.busy || !state.registration || !('Notification' in window))return;
    // Permission is requested synchronously inside this explicit user gesture.
    const permission=Notification.permission==='granted'?Promise.resolve('granted'):Notification.requestPermission();
    void run('正在启用通知…',async()=>{if(await permission!=='granted')throw new Error('通知未获允许。可继续使用页面内提醒；如已拒绝，请在系统设置中修改。');
      const reg=await navigator.serviceWorker.ready;let subscription=await reg.pushManager.getSubscription();let created=false;
      if(!subscription){const encoded=state.push.public_key.replace(/-/g,'+').replace(/_/g,'/');const decoded=atob(encoded+'='.repeat((4-encoded.length%4)%4));const key=Uint8Array.from(decoded,c=>c.charCodeAt(0));subscription=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:key});created=true;}
      try{state.push=await api('/api/push/subscribe',{subscription:subscription.toJSON(),consent:true});renderPush();$('push-feedback').textContent='订阅已提交。可点“发送测试通知”验证这台设备；不保证送达。';}catch(e){if(created)await subscription.unsubscribe().catch(()=>{});throw e;}
    });
  });
  $('push-test').addEventListener('click',()=>run('正在请求测试推送…',async()=>{state.push=await api('/api/push/test',{});renderPush();$('push-feedback').textContent='测试请求已处理，请检查设备通知；请求成功不代表已送达。';}));
  $('push-disable').addEventListener('click',()=>run('正在取消通知订阅…',async()=>{state.push=await api('/api/push/unsubscribe',{});renderPush();const sub=await state.registration?.pushManager.getSubscription();if(sub)await sub.unsubscribe();$('push-feedback').textContent='已取消此实例的推送订阅。行程检查需另行暂停或结束。';}));
  window.addEventListener('offline',()=>setConnection(false));window.addEventListener('online',()=>void poll());document.addEventListener('visibilitychange',()=>{if(!document.hidden)void poll();});
  setInterval(()=>{paintConnection();void poll();},5000);
  void run('正在恢复实例状态…',bootstrap);
})();

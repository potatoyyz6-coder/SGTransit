'use strict';
(() => {
  const $ = id => document.getElementById(id);
  let csrf = '', busy = false, configured = false;
  function error(text) { $('error').textContent = text || ''; $('error').hidden = !text; }
  function controls() {
    for (const id of ['send', 'reset', 'message', 'consent']) $(id).disabled = busy;
    $('send').disabled = busy || !configured;
    for (const b of document.querySelectorAll('[data-action-token]')) b.disabled = busy || b.dataset.used === 'true' || (b.dataset.kind === 'stop' && !configured);
  }
  async function api(path, body) {
    const response = await fetch(path, { method: body ? 'POST' : 'GET', headers: body ? { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf } : {}, body: body ? JSON.stringify(body) : undefined, cache: 'no-store' });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || '请求失败');
    return result;
  }
  function el(tag, text, cls) {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  }
  function action(link, kind = 'read', caption) {
    const b = el('button', caption || link.label, 'inline-action');
    b.setAttribute('aria-label', link.label);
    b.type = 'button'; b.dataset.actionToken = link.token; b.dataset.kind = kind;
    if (kind !== 'stop') b.setAttribute('aria-expanded', 'false');
    b.onclick = () => performAction(b);
    return b;
  }
  function metrics(r) { return el('p', `耗时 ${r.seconds ?? '—'} 秒 · 模型请求 ${r.model_requests ?? '—'} 次 · 工具 ${r.tool_calls ?? 0} 次 · tokens ${r.usage?.total_tokens ?? '未提供'}`, 'metrics'); }
  function stopCards(r) {
    const group = el('div', undefined, 'stop-choices');
    group.setAttribute('role', 'group'); group.setAttribute('aria-label', '选择公交站');
    for (const s of r.candidates.slice(0, 3)) {
      const b = action({ label: '', token: s.action_token }, 'stop');
      b.className = 'stop-card'; b.dataset.stopName = s.name; b.dataset.stopId = s.id;
      b.append(el('strong', s.name), el('span', `站号 ${s.id}`, 'stop-code'));
      const info = [s.match === 'nearby' ? '附近站' : '名称候选'];
      if (s.distance_m !== undefined) info.push(`距候选中心直线 ${Math.round(s.distance_m)} m`);
      if (!s.covered) info.push('当前路网未覆盖');
      b.append(el('small', info.join(' · ')), el('span', '选择此站 ↗', 'choose-label')); group.append(b);
    }
    return group;
  }
  function witness(parent, w, showTiming = true) {
    parent.append(el('p', `完整依据 ${w.route_id} · ${w.itinerary}`, 'route-witness'));
    if (showTiming) parent.append(el('p', w.timing, 'metrics'));
    parent.append(action(w.detail));
  }
  function routeChoice(c) {
    const card = el('article', undefined, 'branch-card compact-route');
    card.dataset.service = c.service_id;
    const heading = el('div', undefined, 'route-overview'), row = c.witness?.row;
    heading.append(el('h3', c.service), el('span', row
      ? `约 ${row.estimated_total_minutes.toFixed(1)} 分钟 · 换乘 ${row.transfers} 次`
      : '全程用时待展开', 'duration-pill'));
    card.append(heading);
    card.append(el('p', c.witness
      ? c.witness.chain || row.services.map(s=>s.replace(/-D[12]$/,'')).join(' → ')
      : '后续服务链待展开', 'route-chain' + (c.witness ? '' : ' pending')));
    const shortAction = {board:'在此上车',continue:'继续乘坐，无需下车',transfer:'可下车换乘'}[c.action] || c.action_text;
    const hint = el('span', shortAction, `action-tag ${c.action}`); hint.title = c.action_text;
    if (c.action !== 'board') card.append(hint);
    if (c.same_downstream) card.append(el('p', `这条已读示例与 ${c.simpler_reference.service} 起步的后续服务链相同；其他接续仍可展开。`, 'variant-note'));
    else if (c.different_preview && c.folded_example_count) card.append(el('p', '保留已读预览中的不同接续；同后续前缀变体仍可查看。', 'variant-note'));
    const next = el('div', undefined, 'tree-next');
    next.append(el('span', c.next_frontier ? `下一决策点 · ${c.next_frontier.name}` : `已读片段到 ${c.end.name}`, 'next-station'), action(c.expand, 'read', '展开选择'));
    card.append(next);
    if (c.witness) { const details = el('details', undefined, 'route-evidence'); details.append(el('summary', '站点与时间分项')); witness(details, c.witness); const note=card.querySelector('.variant-note'); if(note) details.append(note); next.insertBefore(details,next.lastElementChild); }
    return card;
  }
  function decisionView(v, nested = false) {
    const panel = el('section', undefined, 'decision-view compact-tree' + (nested ? ' nested-tree' : ''));
    panel.append(el('h2', `在 ${v.frontier.name} 选择`));
    if (!nested && v.prefixes.length) {
      if (v.prefixes.length === 1) { const p = v.prefixes[0]; panel.append(el('p', `共同前段 · ${p.service}：${p.start.name} → ${p.end.name}`, 'prefix-caption')); }
      else { const prefix = el('details', undefined, 'prefix-history'); prefix.append(el('summary', '查看当前候选的共用前段')); for (const p of v.prefixes) prefix.append(el('p', `${p.service} · ${p.start.name} → ${p.end.name} · ${p.text}`)); panel.append(prefix); }
    }
    if (v.terminal) panel.append(el('p', '这条分支已连接到终点，无需继续换乘。', 'terminal-node'));
    const corridors = v.corridors || v.choices.map(c => ({ start: c.start, end: c.end, options: [c] }));
    const primary = new Set(v.primary_branches || v.choices.slice(0,3).map(c=>c.branch));
    const appendGroups = (parent, isPrimary) => {
      for (const corridor of corridors) {
        const choices = corridor.options.filter(c=>primary.has(c.branch) === isPrimary);
        if (isPrimary && v.primary_branches) choices.sort((a,b)=>v.primary_branches.indexOf(a.branch)-v.primary_branches.indexOf(b.branch));
        if (!choices.length) continue;
        const group = el('section', undefined, 'corridor-card compact-corridor');
        if (choices.length > 1) group.append(el('p', `同一乘车段 · ${choices.map(c=>c.service).join(' / ')}：${corridor.start.name} → ${corridor.end.name}`, 'corridor-path'));
        for (const c of choices) group.append(routeChoice(c));
        parent.append(group);
      }
    };
    appendGroups(panel, true);
    const secondary = v.choices.filter(c=>!primary.has(c.branch));
    if (secondary.length) { const more = el('details', undefined, 'more-connections'); more.append(el('summary', `其他接续与变体 · ${secondary.length} 个服务选择（${secondary.map(c=>c.service).join('、')}）`)); appendGroups(more, false); panel.append(more); }
    const extra=el('details',undefined,'view-extra'); extra.append(el('summary',`原始候选与范围 · ${v.compatible_count} 条，未穷尽`));
    if (v.other_branches.length) {
      const other = el('details'); other.append(el('summary', `此前的其他分支 · ${v.other_branches.length} 个`));
      for (const c of v.other_branches) { const row = el('div', undefined, 'other-branch'); row.append(el('p', `${c.start.name}：${c.service} → ${c.end.name}`), action(c.expand)); other.append(row); }
      extra.append(other);
    }
    if (v.route_families.length) {
      const families = el('details'); families.append(el('summary', `本页原始路线 · ${v.route_families.length} 组服务序列`));
      for (const f of v.route_families) { const folded = el('details', undefined, 'route-family'); folded.append(el('summary', `${f.services} · 本页 ${f.rows.length} 个换乘站变体`)); for (const w of f.rows) { const entry = el('div', undefined, 'route-entry'); witness(entry, w); folded.append(entry); } families.append(folded); }
      extra.append(families);
    }
    if (v.pages.length) { const paging = el('details'), pages = el('div', undefined, 'page-actions'); paging.append(el('summary', '继续查看候选分页')); for (const link of v.pages) pages.append(action(link)); paging.append(pages); extra.append(paging); }
    if (v.other_pairs.length) { const pairs = el('details'); pairs.append(el('summary', '查看其他起终点组合')); for (const link of v.other_pairs) pairs.append(action(link)); extra.append(pairs); }
    if (v.limits.length) { const scope = el('details', undefined, 'view-scope'); scope.append(el('summary', `展示范围 · 当前前缀 ${v.compatible_count} 条候选，尚未穷尽`)); const limits = el('ul', undefined, 'display-limits'); for (const text of v.limits) limits.append(el('li', text)); scope.append(limits); extra.append(scope); }
    panel.append(extra);
    return panel;
  }
  function renderResult(parent, r, nested = false) {
    const hasTree = Boolean(r.decision_views?.length);
    if (!hasTree) parent.append(el('div', r.intro ?? r.text, 'answer'));
    else if (!nested) parent.append(el('p', `${r.departure_time ? '出发 '+r.departure_time+' · ' : ''}离线模型参考 · 非实时到站`, 'tree-caption'));
    if (hasTree && r.reference?.chain && !nested) {
      const ref = r.reference, hero = el('div', undefined, 'reference-preview');
      hero.append(el('small', '一条已核验的路线参考'), el('div', ref.chain, 'reference-chain'),
        el('span', `约 ${ref.total_minutes.toFixed(1)} 分钟 · 换乘 ${ref.transfers} 次`, 'duration-pill'));
      parent.append(hero);
    }
    if (r.kind === 'stop_candidates') parent.append(stopCards(r), el('p', r.hint, 'scope'));
    for (const v of r.decision_views || []) parent.append(decisionView(v, nested));
    const audit=hasTree ? el('details',undefined,'result-audit') : parent;
    if(hasTree) audit.append(el('summary',nested ? '本次读取记录' : '时间参考、模型边界与调用记录'));
    if (r.reference && !nested) { const details = el('details'); details.append(el('summary', '排名首条的时间参考')); witness(details, r.reference); audit.append(details); }
    if (r.notice && !nested) { const scope = el('details', undefined, 'result-scope'); scope.append(el('summary', '模型假设与数据边界'), el('p', r.notice, 'scope')); audit.append(scope); }
    if (!nested) parent.append(metrics(r));
    if (r.trace?.length) { const details = el('details'), list = el('ul'); details.append(el('summary', nested ? '本次读取依据与统计' : '查看工具调用依据')); for (const t of r.trace) list.append(el('li', `${t.tool} · ${t.ok ? '完成' : '未完成'} · ${t.milliseconds}ms`)); details.append(list); if (nested) details.append(metrics(r)); audit.append(details); }
    if(hasTree && audit.children.length>1) parent.append(audit);
  }
  function message(who, text, result) {
    document.body.classList.add('has-conversation');
    const box = el('article', undefined, 'message ' + who); box.append(el('strong', who === 'user' ? '你的需求' : '路线参考'));
    if (result) renderResult(box, { ...result, text }); else box.append(el('div', text, 'answer'));
    $('conversation').append(box); return box;
  }
  async function performAction(b) {
    if (busy || b.dataset.used === 'true') return;
    if (b._panel) { b._panel.hidden = !b._panel.hidden; b.setAttribute('aria-expanded', String(!b._panel.hidden)); return; }
    const isStop = b.dataset.kind === 'stop';
    if (isStop && !$('consent').checked) { error('请先勾选 DeepSeek 数据发送与计费说明。'); return; }
    busy = true; controls(); error(''); $('status').textContent = isStop ? '已选择站点，正在继续处理需求。' : '正在读取已有计划，不调用模型。';
    if (isStop) message('user', `选择 ${b.dataset.stopName}（${b.dataset.stopId}）`);
    try {
      const r = await api('/api/action', { token: b.dataset.actionToken, consent: $('consent').checked });
      if (!r.ok) throw new Error(r.error.message);
      if (isStop) { for (const old of document.querySelectorAll('.stop-card')) old.dataset.used = 'true'; b.classList.add('selected'); message('assistant', r.text, r); }
      else { const expansion = el('div', undefined, 'expand-panel'); renderResult(expansion, r, true); b.after(expansion); b._panel = expansion; b.setAttribute('aria-expanded', 'true'); }
    } catch (e) { error(e.message); } finally { busy = false; controls(); $('status').textContent = ''; }
  }
  for (const b of document.querySelectorAll('[data-example]')) b.onclick = () => { if (!busy) { $('message').value = b.dataset.example; $('message').focus(); } };
  $('form').onsubmit = async event => {
    event.preventDefault(); if (busy) return;
    if (!$('consent').checked) { error('请先勾选 DeepSeek 数据发送与计费说明。'); return; }
    const text = $('message').value.trim(); if (!text) return;
    busy = true; controls(); error(''); $('status').textContent = '正在理解需求并查工具，请稍候。不要重复提交。'; message('user', text);
    try {
      const r = await api('/api/chat', { text, consent: true });
      if (r.ok) { for (const old of document.querySelectorAll('.stop-card')) old.dataset.used = 'true'; message('assistant', r.text, r); $('message').value = ''; }
      else { error(r.error.message); message('assistant', '本次未完成：' + r.error.message, r); }
    } catch (e) { error(e.message + '；若后端仍在处理，请等待，不要连续重发。'); } finally { busy = false; controls(); $('status').textContent = ''; }
  };
  $('reset').onclick = async () => { if (busy) return; busy = true; controls(); try { await api('/api/reset', {}); $('conversation').replaceChildren(); document.body.classList.remove('has-conversation'); error(''); $('status').textContent = '后端对话已清空。'; } catch (e) { error(e.message); } finally { busy = false; controls(); } };
  api('/api/config').then(c => { csrf = c.csrf; configured = c.configured; $('model').textContent = c.model + ' · 只读'; if (!configured) error('后端未读取到 DEEPSEEK_API_KEY，请配置后重启。'); controls(); }).catch(e => { error(e.message); controls(); });
})();

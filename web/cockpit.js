/* TriBody Night Observatory Cockpit Controller (v2)
 * Coordinates the 3D Gravitational Observatory, Horizon Telemetry Strip,
 * Pending Decisions Callout, Task Rows, Strategy Studio, Analytics, and Modals.
 */
(() => {
  'use strict';

  const i18n = window.TriBodyI18n;
  const apiClient = window.TriBodyApi;
  const t = k => i18n.t(k);
  const $ = id => document.getElementById(id);
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const compact = n => Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 2 }).format(n || 0);

  const COLOR_UPGRADE = {
    '#3B82F6': '#7EA4FF',
    '#68A8FF': '#7EA4FF',
    '#10A37F': '#5ED6B2',
    '#3AD6B4': '#5ED6B2',
    '#D97757': '#FFA45E',
    '#E89558': '#FFA45E',
  };
  const starColor = c => COLOR_UPGRADE[String(c || '').toUpperCase()] || c || '#7EA4FF';

  let state = null;
  let tokenDays = 7;
  let filterStatus = 'all';
  let filterRole = '';
  let filterQuery = '';
  let activeTab = 'overview';
  let pollTimer = 0;
  let toastTimer = 0;
  let inspectedTask = null;
  let cmdItems = [];

  const savedTheme = localStorage.getItem('tribody-theme');
  if (savedTheme === 'light' || savedTheme === 'dark') {
    document.documentElement.dataset.theme = savedTheme;
  }

  const requestedRegime = new URLSearchParams(location.search).get('regime');
  const regime = ['stable', 'syzygy'].includes(requestedRegime) ? requestedRegime : 'chaos';
  const orbitScene = window.TriBodyOrbit.mount($('orbitMount'), { standalone: false, regime });
  const strategyStudio = window.TriBodyStrategy
    ? window.TriBodyStrategy.mount($('strategyMount'), {
        onSaved: () => refresh(),
        onToast: msg => showToast(msg),
      })
    : null;

  function showToast(msg) {
    const el = $('toast');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 2600);
  }

  async function api(path, opts = {}) {
    if (apiClient) return apiClient.request(path, opts);
    const res = await fetch(path, {
      cache: 'no-store',
      headers: opts.body ? { 'Content-Type': 'application/json' } : undefined,
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function formatCountdown(iso) {
    if (!iso) return t('resetUnknown');
    const sec = Math.floor((Date.parse(iso) - Date.now()) / 1000);
    if (!Number.isFinite(sec)) return t('resetUnknown');
    if (sec <= 0) return t('resetDue');
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    if (h >= 24) return `${Math.floor(h / 24)}d ${h % 24}h`;
    return `${h}h ${String(m).padStart(2, '0')}m`;
  }

  function formatAgo(iso) {
    if (!iso) return '—';
    const sec = Math.max(0, Math.floor((Date.now() - Date.parse(iso)) / 1000));
    if (!Number.isFinite(sec)) return '—';
    if (sec < 60) return `${sec}s`;
    if (sec < 3600) return `${Math.floor(sec / 60)}m`;
    return `${Math.floor(sec / 3600)}h`;
  }

  function svgRing(pct, color, pressure) {
    const hasPct = typeof pct === 'number' && Number.isFinite(pct);
    const val = hasPct ? Math.max(0, Math.min(100, pct)) : 0;
    const offset = 100 - val;
    const label = hasPct ? `${val.toFixed(0)}%` : '—';
    return `
      <div class="ring-box" style="--card-accent:${esc(color)}">
        <svg viewBox="0 0 72 72" aria-hidden="true">
          <circle class="ring-track" cx="36" cy="36" r="30"/>
          <circle class="ring-arc" data-pressure="${esc(pressure)}" cx="36" cy="36" r="30" pathLength="100"
            style="stroke-dashoffset:${offset.toFixed(1)};opacity:${hasPct ? 1 : 0.16}"/>
        </svg>
        <span class="ring-center">${label}</span>
      </div>
    `;
  }

  function applyI18nStatic() {
    const lang = i18n.getLang();
    document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
    document.querySelectorAll('[data-i18n]').forEach(el => {
      el.textContent = t(el.dataset.i18n);
    });
    document.querySelectorAll('[data-i18n-ph]').forEach(el => {
      el.placeholder = t(el.dataset.i18nPh);
    });
    document.querySelectorAll('[data-i18n-title]').forEach(el => {
      const lbl = t(el.dataset.i18nTitle);
      el.title = lbl;
      el.setAttribute('aria-label', lbl);
    });
    document.querySelectorAll('[data-set-lang]').forEach(b => {
      b.setAttribute('aria-pressed', String(b.dataset.setLang === lang));
    });
    if (strategyStudio) strategyStudio.rerender();
    if (state) renderAll();
  }

  function renderRouting() {
    const lang = i18n.getLang();
    const routing = state?.routing || {};
    if ($('routingText')) $('routingText').textContent = lang === 'zh' ? (routing.summary_zh || '') : (routing.summary_en || '');
    if ($('routingTier')) $('routingTier').textContent = (routing.tier || 'standard').replace(/_/g, ' ');
  }

  function renderAntigravity() {
    const ag = state.antigravity;
    const row = $('agySync');
    if (!row) return;
    row.hidden = !!state.is_demo || !ag;
    if (row.hidden) return;
    const toggle = $('agyToggle');
    toggle.hidden = !state.can_configure_antigravity || !!state.read_only_client;
    toggle.textContent = t(ag.enabled ? 'agyDisable' : 'agyEnable');
    toggle.setAttribute('aria-pressed', String(ag.enabled));
    const message = $('agyStatus');
    if (!ag.enabled) {
      message.textContent = t(toggle.hidden ? 'agyLocal' : 'agyIntro');
      return;
    }
    const quotaKey = {
      ok: 'agyQuotaOk', pending: 'agyQuotaPending', partial: 'agyQuotaPartial',
      missing_cli: 'agyMissing', timeout: 'agyTimeout', cli_error: 'agyCliError',
      invalid_response: 'agyInvalid', unmapped: 'agyUnmapped',
    }[ag.quota_status] || 'agyQuotaUnavailable';
    const activityKey = {
      ok: 'agyActivityOk', pending: 'agyActivityPending', partial: 'agyActivityPartial', unmapped: 'agyUnmapped',
    }[ag.activity_status] || 'agyActivityUnavailable';
    const parts = [t(quotaKey)];
    if (activityKey !== quotaKey) parts.push(t(activityKey));
    if (ag.unattributed > 0) parts.push(t('agyUnattributed').replace('{n}', ag.unattributed));
    message.textContent = parts.join(' · ');
  }

  function renderQuotas() {
    const nodes = state?.orbit?.nodes || [];
    const lang = i18n.getLang();
    const ro = !!state?.read_only_client;
    const auto = state.antigravity?.enabled && !state.is_demo ? { ...state.antigravity.roles } : {};
    if (!state.is_demo && nodes.some(n => n.id === 'executor' && n.source === 'codex_cli')) auto.executor = 'codex';
    const roleSelect = $('quotaForm').elements.namedItem('role');
    for (const option of roleSelect.options) option.disabled = !!auto[option.value];
    if (!roleSelect.value || auto[roleSelect.value]) {
      roleSelect.value = Array.from(roleSelect.options).find(o => !o.disabled)?.value || '';
    }
    $('popoverCalibrate').hidden = ro || !roleSelect.value;
    $('quotaForm').querySelector('button[type=submit]').disabled = $('popoverCalibrate').hidden;

    const zh = lang === 'zh';
    const list = state.orbit?.collaborations || [];
    const names = Object.fromEntries(nodes.map(n=>[n.id,n.provider||n.name]));
    const phases = {
      queued:['待执行','Queued'],running:['执行中','Executing'],review:['待复核','Awaiting review'],
      auditing:['复核中','Reviewing'],rework:['待返工','Rework'],arbitration:['待裁决','Arbitration'],
      paused:['已暂停','Paused'],failed:['执行失败','Failed'],awaiting_confirmation:['待确认','Confirmation'],
      consult:['请示','Consult'],receipt:['已回传','Receipt'],dispatch:['已派发','Dispatched']
    };
    const phase = key=>phases[key]?.[zh?0:1] || key;
    const tones = {hub:'#8FA8FF',executor:'#5ED6B0',advisor:'#F2A36B'};
    const html = nodes.map(n => {
      const pool = i18n.quotaPool(n);
      const activity = n.active ? 'running' : n.activity || 'unknown';
      const status = i18n.activityLabel({activity});
      const source = n.source==='codex_cli'?(activity==='unknown'?(zh?'Codex CLI · 会话未知':'Codex CLI · Activity unknown'):'Codex CLI'):pool?(n.id==='hub'?'Antigravity':pool):i18n.quotaWindow(n);
      const windows = ['5h','7d'].map(key=>{
        const matches = label => label === key || label === key + ' window';
        const win=n.windows?.find(w=>matches(w.window_label)) || (matches(n.window)?n:null);
        const pct=win?.remaining_pct;
        const known=Number.isFinite(pct);
        const reset=known&&win.resets_at?formatCountdown(win.resets_at):'—';
        const fill = pct < 20 ? '#f06464' : pct < 50 ? '#e4ac53' : tones[n.id];
        return `<div class="period" data-known="${known}" style="--fill:${fill}"><span>${key==='5h'?(zh?'5 小时':'5h'):(zh?'7 天':'7d')}</span>
          <b>${known?Number(pct.toFixed(1))+'%':'—'}</b>
          <i style="--left:${known?Math.min(100,Math.max(0,pct)):0}%"></i>
          <time>${esc(reset)}</time></div>`;
      }).join('');
      const sync = n.synced_at ? (zh?'同步于 ':'Synced ')+formatAgo(n.synced_at)+(zh?' 前':' ago') : '';
      return `<article class="quota-card" data-working="${n.active?1:0}" style="--tone:${tones[n.id]}" data-focus-star="${esc(n.id)}">
        <button class="station-name" type="button" data-station="${esc(n.id)}">
          <strong>${esc(names[n.id])}</strong>
          <span data-activity="${esc(activity)}">${esc(status)}</span>
        </button>
        <div class="station-columns"><span>${zh?'窗口':'Window'}</span><span>${zh?'剩余':'Remaining'}</span><span>${zh?'重置倒计时':'Resets in'}</span></div>
        <div class="station-info">${windows}</div>
        <div class="station-foot"><span>${esc(source)}</span><span>${esc(sync)}</span>
        ${auto[n.id] || ro ? '' : `<button type="button" data-edit-quota="${esc(n.id)}">${t('calibrateBtn')}</button>`}</div>
      </article>`;
    }).join('');
    const grid=$('quotaGrid');
    const focused=grid.contains(document.activeElement)?document.activeElement.dataset.station:null;
    if(grid.dataset.render!==html){
      grid.innerHTML=html;
      grid.dataset.render=html;
      if(focused) grid.querySelector('[data-station="'+focused+'"]')?.focus({preventScroll:true});
    }
    for(const n of nodes){
      const pin=$('sky-'+n.id);
      if(!pin) continue;
      pin.querySelector('b').textContent=names[n.id];
      pin.querySelector('span').textContent=i18n.activityLabel({activity:n.active?'running':n.activity||'unknown'});
      pin.dataset.signal=n.active?'running':n.activity||'unknown';
    }
    const busy=nodes.filter(n=>n.active).length;
    $('skyTitle').textContent=zh?'三日凌空':'Three Suns';
    $('skyCount').textContent=zh?busy+' 个模型运行中   /   '+list.length+' 项未结':busy+' running   /   '+list.length+' open';
    const ledger=$('handoffs');
    const links=list.map(row=>{
      const past=(row.history||[]).map(h=>
        '<small>R'+h.round+' '+esc(names[h.source])+' → '+esc(names[h.target])+
        (h.kind==='changes_requested'?(zh?' 退回':' returned'):'')+'  ›</small>').join('');
      const pair=[row.source,row.target].filter(Boolean).map(k=>esc(names[k]||k)).join('  →  ');
      return `<button type="button" data-inspect-task="${esc(row.task_id)}" class="handoff">
        <small>${esc(row.task_id)}</small>${past}<strong>${pair}</strong>
        <span>${esc(phase(row.phase))}</span>
        ${(row.consults || []).map(c => `<strong>${esc(names[c.source])} → ${esc(names[c.target])}</strong><span>${phase('consult')}</span>`).join('')}
        <small>${zh?'第 '+row.round+' 轮':'Round '+row.round}</small>
        <span class="handoff-title">${esc(row.title)}</span></button>`;
    }).join('');
    const body=links || `<div class="quiet">${zh?'暂无未结协作':'No open handoffs'}</div>`;
    if(ledger.dataset.render!==body){ ledger.innerHTML=body; ledger.dataset.render=body; }
    $('handoffTitle').textContent=zh?'任务交接':'Handoffs';
  }


  function renderMenuBarPopover() {
    const nodes = state?.orbit?.nodes || [];
    const pending = (state?.decisions || []).filter(d => d.status === 'pending');
    const running = (state?.tasks || []).filter(tk => tk.status === 'in_progress' || tk.status === 'review');
    const roles = state?.config?.roles || {};
    const ro = !!state?.read_only_client;

    $('menuBarBtn').setAttribute('aria-label', nodes.map(n =>
      n.name + ' ' + (typeof n.remaining_pct === 'number' ? Math.round(n.remaining_pct) + '%' : '—')
    ).join(', '));
    $('menuBarSummary').innerHTML = nodes.map(n => {
      const pct = typeof n.remaining_pct === 'number' ? `${Math.round(n.remaining_pct)}%` : '—';
      return `<span class="menubar-mini-dot"><i style="background:${esc(starColor(n.color))}"></i>${pct}</span>`;
    }).join('');

    $('popoverStatus').textContent = pending.length
      ? t('popoverPending').replace('{n}', pending.length)
      : running.length
        ? t('popoverRunning').replace('{n}', running.length)
        : t('popoverReady');
    $('popoverUpdated').textContent = state?.server_time
      ? new Date(state.server_time).toLocaleTimeString(i18n.getLang() === 'zh' ? 'zh-CN' : 'en-GB', { hour: '2-digit', minute: '2-digit' })
      : '';

    $('popoverRings').innerHTML = nodes.map(n => {
      const col = starColor(n.color);
      const burn = typeof n.burn_rate_pct_per_h === 'number' ? `−${n.burn_rate_pct_per_h.toFixed(1)}%/h` : formatCountdown(n.resets_at);
      return `
        <div class="popover-ring-item">
          ${svgRing(n.remaining_pct, col, n.pressure)}
          <strong>${esc(n.name)}</strong>
          <small>${esc(i18n.activityLabel(n) || burn)}</small>
          ${i18n.quotaPool(n) ? `<small>${esc(i18n.quotaPool(n))}</small>` : ''}
        </div>
      `;
    }).join('');

    const decEl = $('popoverDecision');
    if (pending.length) {
      const top = pending[0];
      decEl.hidden = false;
      decEl.innerHTML = `
        <p class="popover-decision-q">${esc(top.question)}</p>
        <div class="decision-options">
          ${(top.options || []).slice(0, 3).map(opt => `
            <button type="button" ${ro || state.is_demo ? 'disabled' : ''} data-resolve-decision="${esc(top.decision_id)}" data-choice="${esc(opt)}">${esc(opt)}</button>
          `).join('')}
        </div>
      `;
    } else {
      decEl.hidden = true;
    }

    $('popoverTasks').innerHTML = running.length
      ? running.slice(0, 5).map(tk => {
          const color = starColor(roles[tk.owner]?.color);
          const pct = Math.max(0, Math.min(100, Number(tk.progress) || 0));
          return `
            <button type="button" class="popover-task-row" style="--row-color:${esc(color)}" data-inspect-task="${esc(tk.task_id)}">
              <i class="charge-bg" style="width:${pct}%"></i>
              <span class="popover-task-title">${esc(tk.title)}</span>
              <b class="popover-task-pct">${pct}%</b>
            </button>
          `;
        }).join('')
      : `<p class="empty-note">${t('popoverNoTasks')}</p>`;
  }

  function renderDecisions() {
    const list = (state?.decisions || []).filter(d => d.status === 'pending');
    const ro = !!state?.read_only_client;
    const container = $('decisionsList');
    const section = container?.closest('section');
    if (section) section.dataset.empty = String(!list.length);
    if (!list.length) {
      container.innerHTML = '';
      return;
    }
    container.innerHTML = list.map(d => `
      <div class="decision-card">
        <p>${esc(d.question)}</p>
        <div class="decision-options">
          ${(d.options || []).map(opt => {
            const isRec = opt === d.recommended;
            return `<button type="button" ${ro || state.is_demo ? 'disabled' : ''} class="${isRec ? 'rec' : ''}" data-resolve-decision="${esc(d.decision_id)}" data-choice="${esc(opt)}">${esc(opt)}${isRec ? ` · ${t('recommended')}` : ''}</button>`;
          }).join('')}
        </div>
      </div>
    `).join('');
  }

  function renderFilters() {
    const tasks = state?.tasks || [];
    const counts = {
      all: tasks.length,
      in_progress: tasks.filter(x => x.status === 'in_progress').length,
      review: tasks.filter(x => x.status === 'review').length,
      done: tasks.filter(x => x.status === 'done').length,
    };
    const statusSpecs = [
      ['all', `${t('filterAll')} ${counts.all}`],
      ['in_progress', `${t('filterRunning')} ${counts.in_progress}`],
      ['review', `${t('filterReview')} ${counts.review}`],
      ['done', `${t('filterDone')} ${counts.done}`],
    ];
    $('statusFilters').innerHTML = statusSpecs.map(([val, lbl]) =>
      `<button type="button" data-status-chip="${val}" aria-pressed="${filterStatus === val}">${esc(lbl)}</button>`
    ).join('');

    const nodes = state?.orbit?.nodes || [];
    $('roleFilters').innerHTML = [
      `<button type="button" data-filter-chip="" aria-pressed="${filterRole === ''}">${t('filterAll')}</button>`,
      ...nodes.map(n => `<button type="button" data-filter-chip="${esc(n.id)}" aria-pressed="${filterRole === n.id}">${esc(n.name)}</button>`),
    ].join('');
  }

  function renderTasks() {
    const roles = state?.config?.roles || {};
    const q = filterQuery.trim().toLowerCase();
    const ro = !!state?.read_only_client;
    const tasks = (state?.tasks || []).filter(task => {
      if (filterStatus !== 'all' && task.status !== filterStatus) return false;
      if (filterRole && task.owner !== filterRole) return false;
      if (q && !`${task.title} ${task.project} ${task.notes} ${task.task_id}`.toLowerCase().includes(q)) return false;
      return true;
    });
    if ($('taskCount')) $('taskCount').textContent = `${tasks.length}`;
    if (!tasks.length) {
      $('tasksList').innerHTML = `<p class="empty-note">${t('tasksEmpty')}</p>`;
      return;
    }

    const statusLabel = s => ({
      in_progress: i18n.getLang()==='zh'?'执行中':'Executing',
      queued: i18n.getLang()==='zh'?'待执行':'Queued',
      rework: i18n.getLang()==='zh'?'待返工':'Rework',
      review: t('statusReview'),
      done: t('statusDone'),
      blocked: t('statusBlocked'),
    }[s] || s);

    const stageLabel = s => ({
      intake: t('stageIntake'),
      plan: t('stagePlan'),
      execute: t('stageExecute'),
      review: t('stageReview'),
      done: t('stageDone'),
    }[s] || s || '');

    $('tasksList').innerHTML = tasks.map(task => {
      const rInfo = roles[task.owner] || {};
      const color = starColor(rInfo.color);
      const pct = Math.max(0, Math.min(100, Number(task.progress) || 0));
      const canMutate = !ro && !state.is_demo && !task.workflow && !['done','canceled'].includes(task.status);

      return `
        <article class="task-row" style="--task-color:${esc(color)}">
          <div class="task-charge-strip" style="width:${pct}%"></div>
          <div class="task-top">
            <div class="task-title-wrap">
              <span class="task-dot"></span>
              <span class="task-title">${esc(task.title)}</span>
            </div>
            <span class="badge" data-status="${esc(task.status)}">${esc(statusLabel(task.status))} · ${pct}%</span>
          </div>
          <div class="task-meta">
            <span>${esc(task.task_id)}</span>
            <span>${esc(rInfo.name || task.owner)}</span>
            <span>${esc(task.project)}</span>
            <span>${esc(task.track)}</span>
            <span>${esc(stageLabel(task.stage))}</span>
            <span>${formatAgo(task.updated_at)}</span>
            ${task.rework_count ? `<span>R${task.rework_count+1}</span>` : ''}
            ${task.receipt_verified === true ? '<span>SHA-256 ✓</span>' : ''}
          </div>
          ${task.notes ? `<p class="task-notes">${esc(task.notes)}</p>` : ''}
          <div class="task-actions">
            <button type="button" data-inspect-task="${esc(task.task_id)}">${t('inspectBtn')}</button>
            ${canMutate && task.status !== 'review' ? `<button type="button" data-task-status="${esc(task.task_id)}" data-next="review">${t('markReview')}</button>` : ''}
            ${canMutate ? `<button type="button" data-task-rework="${esc(task.task_id)}">${t('markRework')}</button>` : ''}
            ${canMutate ? `<button type="button" data-task-status="${esc(task.task_id)}" data-next="done">${t('markDone')}</button>` : ''}
          </div>
        </article>
      `;
    }).join('');
  }

  function openTaskDetail(taskId) {
    const task = (state?.tasks || []).find(x => x.task_id === taskId);
    if (!task) return;
    inspectedTask = task;
    const roles = state?.config?.roles || {};
    $('detailHeading').textContent = `${task.task_id} · ${task.title}`;
    const evHtml = (task.events || []).length
      ? `<ul class="feed-list">${task.events.slice().reverse().map(ev => `<li><div class="feed-meta"><span>${esc((ev.at || '').slice(11, 19))}</span></div><p>${esc(ev.detail)}</p></li>`).join('')}</ul>`
      : '<p class="empty-note">—</p>';
    $('taskDetailBody').innerHTML = `
      <div class="task-meta">
        <span>${esc(roles[task.owner]?.name || task.owner)}</span>
        <span>${esc(task.project)}</span>
        <span>${esc(task.track)}</span>
        <span>${task.progress ?? 0}%</span>
      </div>
      ${task.notes ? `<p class="detail-notes">${esc(task.notes)}</p>` : ''}
      <h3 class="detail-subhead">${t('detailEvents')}</h3>
      ${evHtml}
    `;
    $('taskDetailDialog').showModal();
  }

  function renderFeeds() {
    const roles = state?.config?.roles || {};
    const dispatches = state?.dispatches || [];
    $('dispatchesFeed').innerHTML = dispatches.length
      ? dispatches.slice(0, 10).map(ev => `
          <li>
            <div class="feed-meta">
              <span>${esc(roles[ev.source]?.name || ev.source)} → ${esc(roles[ev.target]?.name || ev.target)} · ${esc(ev.kind)}</span>
              <span>${esc((ev.at || '').slice(11, 19))}</span>
            </div>
            <p>${esc(ev.summary)}</p>
          </li>
        `).join('')
      : `<li class="empty-note">${t('dispatchesEmpty')}</li>`;

    const budget = state?.routing?.gate_budget || { remaining: 0, limit: 3 };
    if ($('gatesBudget')) $('gatesBudget').textContent = `${t('gatesBudget')}: ${budget.remaining}/${budget.limit}`;
    const gates = state?.gates || [];
    $('gatesFeed').innerHTML = gates.length
      ? gates.slice(0, 8).map(g => `
          <li>
            <div class="feed-meta">
              <span>${esc(g.gate)}</span>
              <span>${esc((g.at || '').slice(11, 19))}</span>
            </div>
            <p>${esc(g.reason || g.event_id)}</p>
          </li>
        `).join('')
      : `<li class="empty-note">${t('gatesEmpty')}</li>`;
  }

  function renderStatusBar() {
    const pill = $('statusPill');
    const isDemo = !!state?.is_demo;
    const ro = !!state?.read_only_client;
    if (pill) {
      pill.dataset.mode = isDemo ? 'demo' : 'live';
    }
    if ($('statusText')) $('statusText').textContent = t(isDemo ? 'statusDemo' : 'statusLive');
    if ($('readOnlyPill')) $('readOnlyPill').hidden = !ro;
  }

  function renderAll() {
    const readouts = '#quotaGrid .ring-center, #tasksList .badge';
    const statusByPhase = {review:'review',auditing:'review',awaiting_confirmation:'review',
      paused:'blocked',arbitration:'blocked',failed:'blocked',rework:'rework',running:'in_progress',
      approved:'done',canceled:'canceled',queued:'queued'};
    for(const task of state.tasks||[]) task.status=statusByPhase[task.workflow?.state]||task.status;
    const before = [...document.querySelectorAll(readouts)].map(el => el.textContent);
    renderStatusBar();
    renderRouting();
    renderAntigravity();
    renderQuotas();
    renderMenuBarPopover();
    renderDecisions();
    renderFilters();
    renderTasks();
    if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
      document.querySelectorAll(readouts).forEach((el, i) => {
        if (before[i] && before[i] !== el.textContent) el.animate({ opacity: [.35, 1] }, 200);
      });
    }
    renderFeeds();
    orbitScene.update(state?.orbit);
    if (strategyStudio) strategyStudio.update(state);
  }

  function renderUsage(data) {
    const zh = i18n.getLang() === 'zh';
    const target = $('modelUsage');
    const rows = data.models || [];
    if (!rows.length) {
      delete target.dataset.view;
      target.textContent = data.is_demo ? '' : zh ? '暂无本机模型统计。缺失的计数不会从订阅额度推算。' : 'No local counters. Quotas are not token counts.';
      return;
    }
    const fmt = n => Number.isFinite(n) ? n.toLocaleString('en-US') : '—';
    const headings = zh ? ['模型','总计','输入','缓存读取','命中率','输出','推理','统计条数'] :
      ['Model','Total','Input','Cache read','Hit rate','Output','Reasoning','Records'];
    const body = [...rows].sort((a,b)=>b.total_tokens-a.total_tokens).map(r=>{
      const hit = r.cache_hit_pct;
      return `<tr><th scope="row"><i class="model-mark" data-model-role="${esc(r.role)}"></i>${esc(r.model)}<small>${esc(state?.config?.roles?.[r.role]?.provider || r.role)}</small></th>
        <td>${fmt(r.total_tokens)}</td><td>${fmt(r.input_tokens)}</td><td>${fmt(r.cached_input_tokens)}</td>
        <td><div class="cache-meter" style="--hit:${Number.isFinite(hit)?hit:0}%">${hit==null?'—':fmt(hit)+'%'}</div></td>
        <td>${fmt(r.output_tokens)}</td><td>${fmt(r.reasoning_output_tokens)}</td>
        <td title="${zh?'可比较缓存的记录 / 总记录':'Cache coverage / records'}">${r.coverage} / ${r.samples}</td></tr>`;
    }).join('');
    const total = field => rows.some(r=>r[field]!=null)?rows.reduce((s,r)=>s+(r[field]||0),0):null;
    const comparable = total('comparable_input');
    const stats = [
      [zh?'总用量':'Total tokens',fmt(data.totals.total)],
      [zh?'缓存命中率':'Cache hit rate',comparable?(total('cached_input_tokens')*100/comparable).toFixed(2)+'%':'—'],
      [zh?'输出':'Output',fmt(total('output_tokens'))],
      [zh?'其中推理':'Reasoning subset',fmt(total('reasoning_output_tokens'))]
    ];
    const content = `<div class="stat-cards">${stats.map(([key,value])=>`<div><span>${key}</span><b>${value}</b></div>`).join('')}</div>
      <div class="usage-scroll"><table><thead><tr>${headings.map(h=>'<th>'+h+'</th>').join('')}</tr></thead>
      <tbody>${body}</tbody></table></div>
      <p>${zh?'本机可读记录，按本地自然日统计，含自动审核。缓存读取已计入输入，推理已计入输出。命中率按可比较记录的缓存读取量 ÷ 输入量加权。末列为可比较条数 / 总条数。— 表示未报告。':'Local calendar days, including automatic reviews. Input includes cache reads, output includes reasoning. Hit rate = cached input / input across comparable records. Last column: comparable / total. — means unreported.'}</p>`;
    if(target.dataset.view!==content){target.innerHTML=content;target.dataset.view=content;}
  }


  let usageRequest = 0;
  async function loadTokens() {
    const request = ++usageRequest;
    try {
      const data = await api(`/api/tokens?days=${tokenDays}`);
      if (request !== usageRequest) return;
      renderUsage(data);
      const hasData = (data.series || []).length > 0 && (data.totals?.total || 0) > 0;
      $('usageEmpty').hidden = hasData;
      $('usageCharts').hidden = !hasData;
      if (!hasData) return;

      const roles = state?.config?.roles || {};
      const ids = ['hub', 'executor', 'advisor'];
      const colors = {
        hub: starColor(roles.hub?.color || '#7EA4FF'),
        executor: starColor(roles.executor?.color || '#5ED6B2'),
        advisor: starColor(roles.advisor?.color || '#FFA45E'),
      };
      const names = {
        hub: roles.hub?.provider || roles.hub?.name || 'Hub',
        executor: roles.executor?.provider || roles.executor?.name || 'Executor',
        advisor: roles.advisor?.provider || roles.advisor?.name || 'Advisor',
      };

      let angle = -Math.PI / 2;
      const arcs = ids.map(id => {
        const sweep = 2 * Math.PI * (data.shares[id] || 0);
        const start = angle;
        angle += sweep;
        if (sweep < 0.01) return '';
        const trim = Math.min(sweep * 0.4, 0.045);
        const a0 = start + trim;
        const a1 = angle - trim;
        const pt = a => `${(100 + 80 * Math.cos(a)).toFixed(2)} ${(100 + 80 * Math.sin(a)).toFixed(2)}`;
        return `<path d="M ${pt(a0)} A 80 80 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${pt(a1)}" fill="none" stroke="${colors[id]}" stroke-width="12" stroke-linecap="round"/>`;
      }).join('');

      $('donutWrap').innerHTML = `
        <h3>${t('usageShare')}</h3>
        <svg viewBox="0 0 200 200" width="200" height="200">
          ${arcs}
          <text x="100" y="96" class="sum">${compact(data.totals.total)}</text>
          <text x="100" y="118" class="sub">${data.days}d ${t('totalLabel')}</text>
        </svg>
        <div class="legend-list">
          ${ids.map(id => `
            <div class="legend-row">
              <span><i style="background:${colors[id]}"></i>${esc(names[id])}</span>
              <b>${compact(data.totals[id])} (${data.shares[id]>0&&data.shares[id]<.001?"&lt;0.1":((data.shares[id] || 0) * 100).toFixed(1)}%)</b>
            </div>
          `).join('')}
        </div>
      `;

      const series = data.series || [];
      const w = Math.max(480, series.length * 46 + 60);
      const left = 48;
      const step = (w - left - 12) / Math.max(1, series.length);
      const maxVal = Math.max(1, ...series.map(r => r.total || 0));
      const grid = [0, 0.5, 1].map(f => `<path d="M ${left} ${190 - f * 170} H ${w - 10}"/><text x="4" y="${194 - f * 170}">${compact(maxVal * f)}</text>`).join('');
      const bars = series.map((r, idx) => {
        const x = left + (idx + 0.5) * step;
        const bw = Math.min(22, step * 0.52);
        let y = 190;
        const segs = ids.map(id => {
          const h = 170 * (r[id] || 0) / maxVal;
          y -= h;
          return h > 0.5 ? `<rect x="${(x - bw / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, h - 1.5).toFixed(1)}" rx="2.5" fill="${colors[id]}"/>` : '';
        }).join('');
        return `<g data-day="${idx}" data-date="${esc(r.label)}" role="button" tabindex="0" aria-label="${esc(r.label)} · ${r.total || 0}">
          <rect class="day-target" x="${x-step/2}" width="${step}" height="218" fill="transparent"/>${segs}<text x="${x.toFixed(1)}" y="208" text-anchor="middle">${esc(r.label)}</text></g>`;
      }).join('');

      const plot = $('barsWrap');
      const signature = JSON.stringify([series, names, colors, i18n.getLang()]);
      if (plot.dataset.signature === signature) return;
      plot.dataset.signature = signature;
      const previous = plot.querySelector('[aria-pressed=true]')?.dataset.date;
      const focused = plot.contains(document.activeElement);
      const scroll = plot.querySelector('.daily-scroll')?.scrollLeft;
      plot.innerHTML = `
        <h3>${t('usageDaily')}</h3>
        <div class="daily-scroll"><svg style="min-width:${w}px" viewBox="0 0 ${w} 220" width="100%" height="220">
          <g class="grid">${grid}</g>
          ${bars}
        </svg></div>
        <output class="day-detail"></output>
        <div class="bar-key">${ids.map(id=>`<span><i style="background:${colors[id]}"></i>${esc(names[id])}</span>`).join('')}</div>
      `;
      const days = [...plot.querySelectorAll('[data-day]')];
      const strip = plot.querySelector('.daily-scroll');
      strip.scrollLeft = scroll ?? strip.scrollWidth;
      function pick(day) {
        const r = series[day.dataset.day];
        days.forEach(el => el.setAttribute('aria-pressed', String(el === day)));
        plot.querySelector('output').textContent = [r.label, ...ids.map(id =>
          names[id] + ' ' + (r[id] || 0).toLocaleString())].join('   ·   ');
      }
      for (const day of days) {
        day.onclick = day.onfocus = () => pick(day);
        day.onkeydown = e => {
          if (['Enter', ' '].includes(e.key)) { e.preventDefault(); pick(day); }
          if (['ArrowLeft','ArrowRight'].includes(e.key)) {
            e.preventDefault();
            days[Number(day.dataset.day)+(e.key==='ArrowLeft'?-1:1)]?.focus();
          }
        };
      }
      const selected = days.find(day => day.dataset.date === previous) || days.at(-1);
      pick(selected);
      if (focused) selected.focus({preventScroll:true});
    } catch {
      if (request !== usageRequest) return;
      $('usageCharts').hidden = true;
      $('modelUsage').textContent = i18n.getLang() === 'zh' ? '用量统计读取失败' : 'Usage data unavailable';
      delete $('modelUsage').dataset.view;
    }
  }

  function renderCmdResults() {
    const raw = $('cmdQuery').value.trim().toLowerCase();
    const isAction = raw.startsWith('>');
    const needle = (isAction ? raw.slice(1) : raw).trim();
    const actions = [
      ['> Open Division Strategy Studio (2)', () => document.querySelector('[data-tab="strategy"]').click()],
      ['> Toggle Menu-Bar HUD (M)', () => toggleMenuBar()],
      ['> Switch Theme (T)', () => $('themeBtn').click()],
      ['> 中文 / English', () => i18n.setLang(i18n.getLang() === 'zh' ? 'en' : 'zh')],
      ['> Refresh (R)', () => $('refreshBtn').click()],
      ['> Open Fullscreen 3D Observatory', () => window.open('/orbit', '_blank')],
      ...($('popoverCalibrate').hidden ? [] : [['> Calibrate Role Quota', () => $('quotaDialog').showModal()]]),
    ];
    const tasks = (state?.tasks || []).map(tk => [`${tk.task_id} · ${tk.title}`, () => openTaskDetail(tk.task_id)]);
    const pool = isAction ? actions : [...actions, ...tasks];
    cmdItems = pool.filter(([label]) => !needle || label.toLowerCase().includes(needle)).slice(0, 40);
    $('cmdResults').innerHTML = cmdItems.length
      ? cmdItems.map(([label], idx) => `<button type="button" data-cmd-idx="${idx}">${esc(label)}</button>`).join('')
      : `<p class="empty-note">${t('cmdNoMatch')}</p>`;
  }

  function toggleMenuBar(force) {
    const pop = $('menuBarPopover');
    const open = force !== undefined ? force : pop.hidden;
    pop.hidden = !open;
    $('menuBarBtn').setAttribute('aria-expanded', String(open));
  }

  async function refresh() {
    clearTimeout(pollTimer);
    if (document.hidden) return;
    try {
      state = await api(`/api/state?lang=${encodeURIComponent(i18n.getLang())}`);
      renderAll();
      if (activeTab === 'usage') loadTokens();
    } catch {
      if ($('statusPill')) $('statusPill').dataset.mode = 'offline';
      if ($('statusText')) $('statusText').textContent = t('statusOffline');
      orbitScene.offline();
      document.querySelectorAll('.sky-label span, #quotaGrid [data-activity]').forEach(el => {
        el.textContent = t('unknown');
        if (el.dataset.activity) el.dataset.activity = 'unknown';
      });
      $('skyCount').textContent = t('statusOffline');
      $('handoffTitle').textContent = t('statusOffline');
      delete $('quotaGrid').dataset.render;
    } finally {
      if (!document.hidden) {
        pollTimer = setTimeout(refresh, state?.antigravity?.enabled ? 2000 : 5000);
      }
    }
  }

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) clearTimeout(pollTimer);
    else refresh();
  });

  // Topbar scroll hairline cue
  const syncScrollState = () => {
    document.body.dataset.scrolled = window.scrollY > 12 ? '1' : '0';
  };
  window.addEventListener('scroll', syncScrollState, { passive: true });
  syncScrollState();

  // Horizon telemetry strip hover -> sky highlight coupling
  const quotaGridEl = $('quotaGrid');
  if (quotaGridEl) {
    quotaGridEl.addEventListener('mouseover', e => {
      const card = e.target.closest('[data-focus-star]');
      if (card) orbitScene.highlightStar?.(card.dataset.focusStar);
    });
    quotaGridEl.addEventListener('mouseout', e => {
      const card = e.target.closest('[data-focus-star]');
      if (!card) return;
      const toCard = e.relatedTarget?.closest?.('[data-focus-star]');
      if (toCard !== card) orbitScene.highlightStar?.(toCard ? toCard.dataset.focusStar : null);
    });
  }

  // Event bindings
  $('menuBarBtn').onclick = e => { e.stopPropagation(); toggleMenuBar(); };
  document.addEventListener('click', e => {
    if (!$('menuBarPopover').hidden && !e.target.closest('.menubar-wrap')) toggleMenuBar(false);
  });
  $('popoverRefresh').onclick = () => { refresh(); showToast(t(state?.is_demo ? 'statusDemo' : 'statusLive')); };
  $('popoverCalibrate').onclick = () => { toggleMenuBar(false); $('quotaDialog').showModal(); };

  $('cmdBtn').onclick = () => { $('cmdQuery').value = ''; renderCmdResults(); $('cmdDialog').showModal(); $('cmdQuery').focus(); };
  $('cmdQuery').oninput = renderCmdResults;
  $('cmdResults').onclick = e => {
    const b = e.target.closest('[data-cmd-idx]');
    if (!b) return;
    $('cmdDialog').close();
    cmdItems[Number(b.dataset.cmdIdx)]?.[1]?.();
  };

  document.querySelectorAll('[data-set-lang]').forEach(btn => { btn.onclick = () => { i18n.setLang(btn.dataset.setLang); refresh(); }; });
  window.addEventListener('tribody-lang', applyI18nStatic);

  $('themeBtn').onclick = () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    localStorage.setItem('tribody-theme', next);
  };
  $('refreshBtn').onclick = () => refresh();
  $('agyToggle').onclick = async () => {
    const toggle = $('agyToggle');
    if (!state?.can_configure_antigravity || state.is_demo || state.read_only_client || toggle.disabled) return;
    toggle.disabled = true;
    try {
      await api('/api/antigravity', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-TriBody-Local': '1' },
        body: JSON.stringify({ enabled: !state.antigravity.enabled }),
      });
      await refresh();
    } catch {
      showToast(t('agyError'));
    } finally {
      toggle.disabled = false;
    }
  };
  document.querySelectorAll('[data-tab]').forEach(btn => {
    btn.onclick = () => {
      activeTab = btn.dataset.tab;
      window.scrollTo(0, 0);
      document.querySelectorAll('[data-tab]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.tab === activeTab)));
      ['overview', 'strategy', 'usage'].forEach(name => { $(`tab-${name}`).hidden = name !== activeTab; });
      if (activeTab === 'usage') loadTokens();
      if (activeTab === 'strategy' && strategyStudio && state) strategyStudio.update(state);
    };
  });

  $('usageRangeGroup').onclick = e => {
    const b = e.target.closest('[data-days]');
    if (!b) return;
    tokenDays = Number(b.dataset.days);
    $('usageRangeGroup').querySelectorAll('[data-days]').forEach(el => el.setAttribute('aria-pressed', String(el === b)));
    loadTokens();
  };

  $('statusFilters').onclick = e => {
    const b = e.target.closest('[data-status-chip]');
    if (!b) return;
    filterStatus = b.dataset.statusChip;
    renderFilters();
    renderTasks();
  };
  $('roleFilters').onclick = e => {
    const b = e.target.closest('[data-filter-chip]');
    if (!b) return;
    filterRole = b.dataset.filterChip;
    renderFilters();
    renderTasks();
  };
  window.addEventListener('tribody-filter-role', e => { filterRole = e.detail || ''; renderFilters(); renderTasks(); });
  $('taskSearch').oninput = e => { filterQuery = e.target.value; renderTasks(); };

  document.addEventListener('click', async e => {
    const editQ = e.target.closest('[data-edit-quota]');
    if (editQ) {
      e.stopPropagation();
      $('quotaForm').elements.namedItem('role').value = editQ.dataset.editQuota;
      $('quotaDialog').showModal();
      return;
    }
    const focusCard = e.target.closest('[data-focus-star]');
    if (focusCard) {
      orbitScene.focusStar(focusCard.dataset.focusStar);
      return;
    }
    const inspectBtn = e.target.closest('[data-inspect-task]');
    if (inspectBtn) {
      toggleMenuBar(false);
      openTaskDetail(inspectBtn.dataset.inspectTask);
      return;
    }
    const decBtn = e.target.closest('[data-resolve-decision]');
    if (decBtn && !state?.is_demo && !state?.read_only_client) {
      await api('/api/decisions/resolve', { method: 'POST', body: JSON.stringify({ decision_id: decBtn.dataset.resolveDecision, chosen: decBtn.dataset.choice }) });
      await refresh();
      return;
    }
    const stBtn = e.target.closest('[data-task-status]');
    if (stBtn && !state?.is_demo && !state?.read_only_client) {
      await api('/api/tasks/update', { method: 'POST', body: JSON.stringify({ task_id: stBtn.dataset.taskStatus, status: stBtn.dataset.next }) });
      await refresh();
      return;
    }
    const rwBtn = e.target.closest('[data-task-rework]');
    if (rwBtn && !state?.is_demo && !state?.read_only_client) {
      const tk = (state?.tasks || []).find(x => x.task_id === rwBtn.dataset.taskRework);
      await api('/api/tasks/update', { method: 'POST', body: JSON.stringify({ task_id: rwBtn.dataset.taskRework, status: 'in_progress', rework_count: (tk?.rework_count || 0) + 1 }) });
      await refresh();
      return;
    }
  });

  $('copyBriefBtn').onclick = async () => {
    if (!inspectedTask) return;
    const text = `[${inspectedTask.task_id}] ${inspectedTask.title}\nProject: ${inspectedTask.project} | Owner: ${inspectedTask.owner} | Stage: ${inspectedTask.stage}\n${inspectedTask.notes || ''}`;
    try { await navigator.clipboard.writeText(text); showToast(t('copied')); } catch {}
  };

  document.querySelectorAll('[data-close-modal]').forEach(btn => { btn.onclick = () => btn.closest('dialog').close(); });

  $('quotaForm').onsubmit = async e => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const resetLocal = fd.get('resets_at');
    const payload = {
      role: fd.get('role'),
      remaining_pct: Number(fd.get('remaining_pct')),
      burn_rate_pct_per_h: fd.get('burn_rate_pct_per_h') ? Number(fd.get('burn_rate_pct_per_h')) : null,
      window_label: fd.get('window_label') || '5h window',
      resets_at: resetLocal ? new Date(String(resetLocal)).toISOString() : null,
      source: 'manual',
    };
    if (state?.is_demo) return showToast(t('statusDemo'));
    await api('/api/quotas', { method: 'POST', body: JSON.stringify(payload) });
    $('quotaDialog').close();
    await refresh();
  };

  // Keyboard shortcuts
  document.addEventListener('keydown', e => {
    if (e.isComposing) return;
    const key = e.key.toLowerCase();
    if ((e.metaKey || e.ctrlKey) && key === 'k') {
      e.preventDefault();
      if (e.repeat) return;
      if ($('cmdDialog').open) $('cmdDialog').close();
      else $('cmdBtn').click();
      return;
    }
    if (key === 'escape') { toggleMenuBar(false); return; }
    if (document.querySelector('dialog[open]') || e.target.closest('input,textarea,select')) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (key === 'm') { e.preventDefault(); toggleMenuBar(); }
    else if (key === '1') document.querySelector('[data-tab="overview"]').click();
    else if (key === '2') document.querySelector('[data-tab="strategy"]').click();
    else if (key === '3') document.querySelector('[data-tab="usage"]').click();
    else if (key === 'r') refresh();
    else if (key === 't') $('themeBtn').click();
    else if (key === '/') { e.preventDefault(); document.querySelector('[data-tab="overview"]').click(); $('taskSearch').focus(); }
    else if (e.key === '?') $('helpDialog').showModal();
  });

  applyI18nStatic();
  refresh();
})();

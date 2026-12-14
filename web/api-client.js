/* TriBody Frontend API Adapter & Codex Backend Integration Boundary
 *
 * Centralizes all HTTP telemetry & mutation calls against the local TriBody
 * server and defines forward-compatible extension hooks for upcoming Codex
 * backend capabilities (custom division strategies, mutual review workflows,
 * and dynamic scheduler policies) with graceful local fallback.
 */
(() => {
  'use strict';

  const STRATEGY_LOCAL_KEY = 'tribody-division-strategy-v1';

  const DEFAULT_STRATEGY = {
    schema_version: 1,
    preset: 'balanced_three_body',
    division_matrix: {
      architecture_planning: { primary: 'hub', reviewer: 'advisor' },
      visual_aesthetic_design: { primary: 'advisor', reviewer: 'hub' },
      multi_file_engineering: { primary: 'executor', reviewer: 'hub' },
      test_and_verification: { primary: 'executor', reviewer: 'hub' },
      rework_arbitration: { primary: 'advisor', reviewer: 'hub' },
    },
    mutual_review: {
      require_receipt_hash: true,
      rework_stop_limit: 3,
      advisor_brief_max_kb: 3,
      cross_audit_enabled: true,
    },
    thresholds: {
      hub_thin_threshold_pct: 30,
      executor_recovery_threshold_pct: 20,
      advisor_breaker_threshold_pct: 30,
      advisor_5h_gate_limit: 3,
    },
  };

  async function request(path, opts = {}) {
    const headers = { ...(opts.headers || {}) };
    if (opts.body && !headers['Content-Type']) {
      headers['Content-Type'] = 'application/json';
    }
    const res = await fetch(path, {
      cache: 'no-store',
      ...opts,
      headers: Object.keys(headers).length ? headers : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || `HTTP ${res.status}`);
      err.status = res.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  function loadLocalStrategy(serverConfig = null) {
    let saved = null;
    try {
      const raw = localStorage.getItem(STRATEGY_LOCAL_KEY);
      if (raw) saved = JSON.parse(raw);
    } catch {}
    const merged = structuredClone(DEFAULT_STRATEGY);
    if (saved && typeof saved === 'object') {
      if (saved.preset) merged.preset = saved.preset;
      if (saved.division_matrix) Object.assign(merged.division_matrix, saved.division_matrix);
      if (saved.mutual_review) Object.assign(merged.mutual_review, saved.mutual_review);
      if (saved.thresholds) Object.assign(merged.thresholds, saved.thresholds);
    }
    // Sync live backend routing thresholds when present in config.json
    const rt = serverConfig?.routing;
    const ag = serverConfig?.advisor_gates;
    if (rt) {
      if (typeof rt.hub_thin_threshold_pct === 'number') merged.thresholds.hub_thin_threshold_pct = rt.hub_thin_threshold_pct;
      if (typeof rt.executor_recovery_threshold_pct === 'number') merged.thresholds.executor_recovery_threshold_pct = rt.executor_recovery_threshold_pct;
      if (typeof rt.advisor_breaker_threshold_pct === 'number') merged.thresholds.advisor_breaker_threshold_pct = rt.advisor_breaker_threshold_pct;
      if (typeof rt.rework_stop_limit === 'number') merged.mutual_review.rework_stop_limit = rt.rework_stop_limit;
    }
    if (ag && typeof ag.normal_limit === 'number') {
      merged.thresholds.advisor_5h_gate_limit = ag.normal_limit;
    }
    return merged;
  }

  async function saveStrategy(strategy) {
    // Snapshot once so edits made while the request is in flight stay unsaved.
    strategy = structuredClone(strategy);

    // Fall back only if the dedicated strategy endpoint does not exist.
    try {
      const result = await request('/api/strategy', {
        method: 'POST',
        body: JSON.stringify(strategy),
      });
      try { localStorage.setItem(STRATEGY_LOCAL_KEY, JSON.stringify(strategy)); } catch {}
      return result;
    } catch (err) {
      if (err.status !== 404) throw err;
    }

    // A draft is the only copy of the matrix on legacy servers. Fail before
    // touching thresholds if the browser cannot store that draft.
    localStorage.setItem(STRATEGY_LOCAL_KEY, JSON.stringify(strategy));
    const patch = {
      routing: {
        hub_thin_threshold_pct: Number(strategy.thresholds.hub_thin_threshold_pct),
        executor_recovery_threshold_pct: Number(strategy.thresholds.executor_recovery_threshold_pct),
        advisor_breaker_threshold_pct: Number(strategy.thresholds.advisor_breaker_threshold_pct),
        rework_stop_limit: Number(strategy.mutual_review.rework_stop_limit),
      },
      advisor_gates: {
        normal_limit: Number(strategy.thresholds.advisor_5h_gate_limit),
      },
    };
    const cfgRes = await request('/api/config', {
      method: 'POST',
      body: JSON.stringify(patch),
    });
    return { ok: true, persisted_to: 'config+local', config: cfgRes.config, strategy };
  }

  window.TriBodyApi = {
    request,
    DEFAULT_STRATEGY,
    getState: (lang, demo = null) => {
      const qs = new URLSearchParams({ lang });
      if (demo === true) qs.set('demo', '1');
      if (demo === false) qs.set('demo', '0');
      return request(`/api/state?${qs.toString()}`);
    },
    getTokens: days => request(`/api/tokens?days=${encodeURIComponent(days)}`),
    getRemoteInfo: () => request('/api/remote-info'),
    toggleDemo: enabled => request('/api/demo/toggle', { method: 'POST', body: JSON.stringify({ enabled }) }),
    toggleAntigravity: enabled => request('/api/antigravity', {
      method: 'POST',
      headers: { 'X-TriBody-Local': '1' },
      body: JSON.stringify({ enabled }),
    }),
    patchConfig: patch => request('/api/config', { method: 'POST', body: JSON.stringify(patch) }),
    setQuota: payload => request('/api/quotas', { method: 'POST', body: JSON.stringify(payload) }),
    createTask: payload => request('/api/tasks', { method: 'POST', body: JSON.stringify(payload) }),
    updateTask: payload => request('/api/tasks/update', { method: 'POST', body: JSON.stringify(payload) }),
    resolveDecision: (decisionId, chosen) => request('/api/decisions/resolve', {
      method: 'POST',
      body: JSON.stringify({ decision_id: decisionId, chosen }),
    }),
    recordDispatch: payload => request('/api/dispatches', { method: 'POST', body: JSON.stringify(payload) }),
    loadLocalStrategy,
    saveStrategy,
  };
})();

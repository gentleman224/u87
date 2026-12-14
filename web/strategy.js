/* TriBody Division Strategy, Mutual Review & Quota Guardrails Studio (v2)
 *
 * Lets users customize how Gemini (Hub), Codex (Executor), and Claude (Advisor)
 * divide tasks, cross-review deliverables, and enforce quota circuit breakers.
 * Persists supported thresholds to /api/config today and exposes a clean JSON
 * policy schema ready for Codex's upcoming scheduler & strategy backend.
 */
(() => {
  'use strict';

  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const ROLE_COLORS = {
    hub: 'var(--body-hub, #7EA4FF)',
    executor: 'var(--body-executor, #5ED6B2)',
    advisor: 'var(--body-advisor, #FFA45E)',
  };

  const PRESETS = {
    balanced_three_body: {
      title_zh: '三体均衡 · 经典三轨',
      title_en: 'Balanced Three-Body',
      desc_zh: 'Gemini 统筹与验收，Codex 主力工程交付，Claude 把关审美与架构分叉。',
      desc_en: 'Gemini coordinates & verifies, Codex executes engineering, Claude guards visual & plan gates.',
      weights: { hub: 3.6, executor: 3.8, advisor: 3.2 },
      matrix: {
        architecture_planning: { primary: 'hub', reviewer: 'advisor' },
        visual_aesthetic_design: { primary: 'advisor', reviewer: 'hub' },
        multi_file_engineering: { primary: 'executor', reviewer: 'hub' },
        test_and_verification: { primary: 'executor', reviewer: 'hub' },
        rework_arbitration: { primary: 'advisor', reviewer: 'hub' },
      },
      thresholds: { hub_thin_threshold_pct: 30, executor_recovery_threshold_pct: 20, advisor_breaker_threshold_pct: 30, advisor_5h_gate_limit: 3 },
    },
    creative_aesthetic_lead: {
      title_zh: '审美优先 · 创意共创',
      title_en: 'Aesthetic & Creative Lead',
      desc_zh: '高创意密度项目：Claude 深度主导视觉与体验方向，Gemini 联合评审与工程落地。',
      desc_en: 'Design-forward workflow: Claude leads visual & UX direction with Gemini co-review and implementation.',
      weights: { hub: 3.4, executor: 2.5, advisor: 4.5 },
      matrix: {
        architecture_planning: { primary: 'advisor', reviewer: 'hub' },
        visual_aesthetic_design: { primary: 'advisor', reviewer: 'hub' },
        multi_file_engineering: { primary: 'hub', reviewer: 'executor' },
        test_and_verification: { primary: 'executor', reviewer: 'hub' },
        rework_arbitration: { primary: 'advisor', reviewer: 'hub' },
      },
      thresholds: { hub_thin_threshold_pct: 25, executor_recovery_threshold_pct: 20, advisor_breaker_threshold_pct: 20, advisor_5h_gate_limit: 5 },
    },
    engineering_sprint: {
      title_zh: '工程冲刺 · 高并发执行',
      title_en: 'Engineering Sprint',
      desc_zh: 'Codex 承担密集多文件重构与测试矩阵，Gemini 自动化复验，仅在返工超限时请示 Claude。',
      desc_en: 'Codex owns heavy multi-file builds & test loops; Gemini verifies receipts; Claude arbitrates rework only.',
      weights: { hub: 3.2, executor: 4.6, advisor: 2.3 },
      matrix: {
        architecture_planning: { primary: 'hub', reviewer: 'executor' },
        visual_aesthetic_design: { primary: 'hub', reviewer: 'advisor' },
        multi_file_engineering: { primary: 'executor', reviewer: 'hub' },
        test_and_verification: { primary: 'executor', reviewer: 'hub' },
        rework_arbitration: { primary: 'advisor', reviewer: 'executor' },
      },
      thresholds: { hub_thin_threshold_pct: 30, executor_recovery_threshold_pct: 15, advisor_breaker_threshold_pct: 35, advisor_5h_gate_limit: 2 },
    },
    quota_conservation: {
      title_zh: '省额护航 · 稳态节能',
      title_en: 'Quota Conservation',
      desc_zh: '高额度保护阈值，严格压缩上下文与稀缺顾问调用次数，延长三体连续作战续航。',
      desc_en: 'Strict threshold guardrails and tighter advisor gate cap to maximize multi-day runway.',
      weights: { hub: 4.2, executor: 3.4, advisor: 2.0 },
      matrix: {
        architecture_planning: { primary: 'hub', reviewer: 'hub' },
        visual_aesthetic_design: { primary: 'hub', reviewer: 'advisor' },
        multi_file_engineering: { primary: 'executor', reviewer: 'hub' },
        test_and_verification: { primary: 'executor', reviewer: 'hub' },
        rework_arbitration: { primary: 'advisor', reviewer: 'hub' },
      },
      thresholds: { hub_thin_threshold_pct: 40, executor_recovery_threshold_pct: 30, advisor_breaker_threshold_pct: 40, advisor_5h_gate_limit: 1 },
    },
  };

  const WORK_DOMAINS = [
    { key: 'architecture_planning', zh: '系统架构与任务拆解', en: 'Architecture & Planning' },
    { key: 'visual_aesthetic_design', zh: '视觉审美与创意决策', en: 'Visual & Creative Direction' },
    { key: 'multi_file_engineering', zh: '多文件工程开发与重构', en: 'Multi-File Implementation' },
    { key: 'test_and_verification', zh: '测试矩阵与回执核验', en: 'Verification & Test Matrix' },
    { key: 'rework_arbitration', zh: '分歧仲裁与返工熔断', en: 'Rework & Conflict Arbitration' },
  ];

  function presetGlyphSvg(weights) {
    return `
      <svg class="preset-glyph" viewBox="0 0 46 18" width="46" height="18" aria-hidden="true">
        <path d="M9 11 Q23 3 37 11" fill="none" stroke="currentColor" stroke-opacity="0.18" stroke-width="0.9"/>
        <circle cx="9" cy="11" r="${weights.hub}" fill="var(--body-hub, #7EA4FF)"/>
        <circle cx="23" cy="6.5" r="${weights.executor}" fill="var(--body-executor, #5ED6B2)"/>
        <circle cx="37" cy="11" r="${weights.advisor}" fill="var(--body-advisor, #FFA45E)"/>
      </svg>
    `;
  }

  function sliderPct(val, min, max) {
    return `${(((Number(val) - min) / (max - min)) * 100).toFixed(1)}%`;
  }

  window.TriBodyStrategy = {
    mount(container, { onSaved, onToast }) {
      const i18n = window.TriBodyI18n;
      const api = window.TriBodyApi;
      const t = k => i18n.t(k);

      let currentState = null;
      let policy = api.loadLocalStrategy(null);

      function roleName(id) {
        const r = currentState?.config?.roles?.[id];
        if (!r) return id;
        return r.provider ? `${r.name} (${r.provider})` : r.name;
      }

      function render() {
        const lang = i18n.getLang();
        const isZh = lang === 'zh';
        const ro = !!currentState?.read_only_client;
        const roleOptions = ['hub', 'executor', 'advisor']
          .map(id => `<option value="${id}">${esc(roleName(id))}</option>`)
          .join('');

        container.innerHTML = `
          <section class="strategy-section">
            <div class="panel-head">
              <div>
                <h2>${t('strategyPresetsTitle')}</h2>
                <p class="empty-note">${t('strategyLead')}</p>
              </div>
              <div class="strategy-actions">
                <button type="button" id="copyStrategyJsonBtn">${t('strategyCopyJson')}</button>
                <button type="button" id="saveStrategyBtn" class="primary" ${ro ? 'disabled' : ''}>${t('strategySave')}</button>
              </div>
            </div>
            <div class="preset-grid">
              ${Object.entries(PRESETS).map(([id, p]) => `
                <button type="button" class="preset-card" data-preset="${id}" aria-pressed="${policy.preset === id}">
                  <div class="preset-head">
                    ${presetGlyphSvg(p.weights)}
                  </div>
                  <strong>${esc(isZh ? p.title_zh : p.title_en)}</strong>
                  <span>${esc(isZh ? p.desc_zh : p.desc_en)}</span>
                </button>
              `).join('')}
            </div>
          </section>

          <div class="strategy-grid">
            <section class="strategy-section">
              <div class="panel-head">
                <h2>${t('strategyMatrixTitle')}</h2>
              </div>
              <table class="matrix-table">
                <thead>
                  <tr>
                    <th>${t('strategyDomainCol')}</th>
                    <th>${t('strategyPrimaryCol')}</th>
                    <th>${t('strategyReviewerCol')}</th>
                  </tr>
                </thead>
                <tbody>
                  ${WORK_DOMAINS.map(d => {
                    const row = policy.division_matrix[d.key] || { primary: 'hub', reviewer: 'advisor' };
                    return `
                      <tr>
                        <td>${esc(isZh ? d.zh : d.en)}</td>
                        <td>
                          <select data-matrix-primary="${d.key}" data-role="${esc(row.primary)}" ${ro ? 'disabled' : ''}>
                            ${roleOptions.replace(`value="${row.primary}"`, `value="${row.primary}" selected`)}
                          </select>
                        </td>
                        <td>
                          <select data-matrix-reviewer="${d.key}" data-role="${esc(row.reviewer)}" ${ro ? 'disabled' : ''}>
                            ${roleOptions.replace(`value="${row.reviewer}"`, `value="${row.reviewer}" selected`)}
                          </select>
                        </td>
                      </tr>
                    `;
                  }).join('')}
                </tbody>
              </table>
            </section>

            <section class="strategy-section">
              <div class="panel-head">
                <h2>${t('strategyReviewTitle')}</h2>
              </div>
              <div class="review-flow-list">
                <div class="review-rule-row">
                  <div>
                    <strong>${t('reviewRule1Title')}</strong>
                    <small>${t('reviewRule1Desc')}</small>
                  </div>
                  <span class="review-chain">${esc(roleName('executor'))} → ${esc(roleName('hub'))}</span>
                </div>
                <div class="review-rule-row">
                  <div>
                    <strong>${t('reviewRule2Title')}</strong>
                    <small>${t('reviewRule2Desc')}</small>
                  </div>
                  <span class="review-chain">${esc(roleName('hub'))} ⇄ ${esc(roleName('advisor'))}</span>
                </div>
                <div class="review-rule-row">
                  <div>
                    <strong>${t('reviewRule3Title')}</strong>
                    <small>${t('reviewRule3Desc')}</small>
                  </div>
                  <span class="review-chain">Rework ≥ <span id="reworkLimit">${policy.mutual_review.rework_stop_limit}</span> → ${esc(roleName('advisor'))}</span>
                </div>
              </div>

              <div class="threshold-list">
                <div class="threshold-item" data-role="advisor" style="--slider-accent:${ROLE_COLORS.advisor};--pct:${sliderPct(policy.mutual_review.rework_stop_limit, 1, 5)}">
                  <label>
                    <span>${t('threshReworkLimit')}</span>
                    <output id="outRework">${policy.mutual_review.rework_stop_limit}</output>
                  </label>
                  <input type="range" min="1" max="5" step="1" value="${policy.mutual_review.rework_stop_limit}" data-review-key="rework_stop_limit" ${ro ? 'disabled' : ''}>
                </div>
              </div>
            </section>

            <section class="strategy-section strategy-thresholds">
              <div class="panel-head">
                <h2>${t('strategyThresholdsTitle')}</h2>
              </div>
              <div class="threshold-list">
                <div class="threshold-item" data-role="hub" style="--slider-accent:${ROLE_COLORS.hub};--pct:${sliderPct(policy.thresholds.hub_thin_threshold_pct, 10, 60)}">
                  <label>
                    <span>${t('threshHubThin')}</span>
                    <output>${policy.thresholds.hub_thin_threshold_pct}%</output>
                  </label>
                  <input type="range" min="10" max="60" step="5" value="${policy.thresholds.hub_thin_threshold_pct}" data-thresh-key="hub_thin_threshold_pct" ${ro ? 'disabled' : ''}>
                </div>
                <div class="threshold-item" data-role="executor" style="--slider-accent:${ROLE_COLORS.executor};--pct:${sliderPct(policy.thresholds.executor_recovery_threshold_pct, 5, 50)}">
                  <label>
                    <span>${t('threshExecRec')}</span>
                    <output>${policy.thresholds.executor_recovery_threshold_pct}%</output>
                  </label>
                  <input type="range" min="5" max="50" step="5" value="${policy.thresholds.executor_recovery_threshold_pct}" data-thresh-key="executor_recovery_threshold_pct" ${ro ? 'disabled' : ''}>
                </div>
                <div class="threshold-item" data-role="advisor" style="--slider-accent:${ROLE_COLORS.advisor};--pct:${sliderPct(policy.thresholds.advisor_breaker_threshold_pct, 10, 60)}">
                  <label>
                    <span>${t('threshAdvBreaker')}</span>
                    <output>${policy.thresholds.advisor_breaker_threshold_pct}%</output>
                  </label>
                  <input type="range" min="10" max="60" step="5" value="${policy.thresholds.advisor_breaker_threshold_pct}" data-thresh-key="advisor_breaker_threshold_pct" ${ro ? 'disabled' : ''}>
                </div>
                <div class="threshold-item" data-role="advisor" style="--slider-accent:${ROLE_COLORS.advisor};--pct:${sliderPct(policy.thresholds.advisor_5h_gate_limit, 0, 8)}">
                  <label>
                    <span>${t('threshAdvGateCap')}</span>
                    <output>${policy.thresholds.advisor_5h_gate_limit} / 5h</output>
                  </label>
                  <input type="range" min="0" max="8" step="1" value="${policy.thresholds.advisor_5h_gate_limit}" data-thresh-key="advisor_5h_gate_limit" ${ro ? 'disabled' : ''}>
                </div>
              </div>
            </section>
          </div>

          <details class="contract-disclosure">
            <summary>
              <span>${t('strategyContractTitle')}</span>
              <small>POST /api/strategy</small>
            </summary>
            <p class="empty-note">${t('strategyContractDesc')}</p>
            <textarea class="contract-preview" id="strategyContractPreview" readonly>${esc(JSON.stringify(policy, null, 2))}</textarea>
          </details>
        `;

        container.querySelectorAll('input[type=range]').forEach(input => {
          input.setAttribute('aria-label', input.previousElementSibling.querySelector('span').textContent);
        });
        for (const select of container.querySelectorAll('.matrix-table select')) {
          const row = select.closest('tr');
          const col = select.closest('td').cellIndex;
          select.setAttribute('aria-label', row.cells[0].textContent + ' · ' +
            container.querySelector('thead tr').cells[col].textContent);
        }
        bind();
      }

      function updatePreview() {
        policy.preset = 'custom';
        container.querySelector('[data-preset][aria-pressed=true]')?.setAttribute('aria-pressed', 'false');
        const el = container.querySelector('#strategyContractPreview');
        if (el) el.value = JSON.stringify(policy, null, 2);
      }

      function bind() {
        container.querySelectorAll('[data-preset]').forEach(btn => {
          btn.onclick = () => {
            const p = PRESETS[btn.dataset.preset];
            if (!p) return;
            policy.preset = btn.dataset.preset;
            policy.division_matrix = structuredClone(p.matrix);
            policy.thresholds = structuredClone(p.thresholds);
            render();
          };
        });

        container.querySelectorAll('[data-matrix-primary]').forEach(sel => {
          sel.onchange = () => {
            policy.division_matrix[sel.dataset.matrixPrimary].primary = sel.value;
            sel.dataset.role = sel.value;
            policy.preset = 'custom';
            updatePreview();
          };
        });

        container.querySelectorAll('[data-matrix-reviewer]').forEach(sel => {
          sel.onchange = () => {
            policy.division_matrix[sel.dataset.matrixReviewer].reviewer = sel.value;
            sel.dataset.role = sel.value;
            policy.preset = 'custom';
            updatePreview();
          };
        });

        container.querySelectorAll('[data-thresh-key]').forEach(inp => {
          inp.oninput = () => {
            const key = inp.dataset.threshKey;
            policy.thresholds[key] = Number(inp.value);
            const item = inp.closest('.threshold-item');
            if (item) {
              item.style.setProperty('--pct', sliderPct(inp.value, Number(inp.min), Number(inp.max)));
              const out = item.querySelector('output');
              if (out) out.textContent = key === 'advisor_5h_gate_limit' ? `${inp.value} / 5h` : `${inp.value}%`;
            }
            updatePreview();
          };
        });

        container.querySelectorAll('[data-review-key]').forEach(inp => {
          inp.oninput = () => {
            policy.mutual_review[inp.dataset.reviewKey] = Number(inp.value);
            const item = inp.closest('.threshold-item');
            if (item) item.style.setProperty('--pct', sliderPct(inp.value, Number(inp.min), Number(inp.max)));
            const out = container.querySelector('#outRework');
            if (out) out.textContent = inp.value;
            container.querySelector('#reworkLimit').textContent = inp.value;
            updatePreview();
          };
        });

        const copyBtn = container.querySelector('#copyStrategyJsonBtn');
        if (copyBtn) {
          copyBtn.onclick = async () => {
            try {
              await navigator.clipboard.writeText(JSON.stringify(policy, null, 2));
              onToast?.(t('copied'));
            } catch {}
          };
        }

        const saveBtn = container.querySelector('#saveStrategyBtn');
        if (saveBtn) {
          saveBtn.onclick = async () => {
            saveBtn.disabled = true;
            try {
              const result = await api.saveStrategy(policy);
              onToast?.(t(result.persisted_to === 'config+local' ? 'strategyDraftSaved' : 'strategySaved'));
              onSaved?.();
            } catch (e) {
              onToast?.(e.message || 'Error');
            } finally {
              saveBtn.disabled = false;
            }
          };
        }
      }

      return {
        update(state) {
          // Telemetry refreshes must not replace focused controls or close the contract.
          const isFirst = !currentState;
          const changed = isFirst || currentState.read_only_client !== state.read_only_client
            || JSON.stringify(currentState.config?.roles) !== JSON.stringify(state.config?.roles);
          currentState = state;
          if (isFirst && state?.config) {
            policy = api.loadLocalStrategy(state.config);
          }
          if (changed) render();
        },
        rerender() {
          render();
        },
      };
    },
  };
})();

/* 启途鉴约 · Agent 控制台 v2
 * 三栏 + 顶栏 + 底栏布局，SSE 订阅 Run 事件流
 * 第二阶段新增：
 *  - 刷新恢复：URL ?run_id=xxx 自动从 SQLite 恢复现场
 *  - SSE 断线重连带 from_seq 增量补齐
 *  - 工具卡片：重试/跳过/查看原始输出
 *  - 审批卡片：修改参数后批准（占位 UI）
 *  - 右侧检查器：成本统计区 + 记忆区（3 类区分 + 删除）
 *  - 不暴露思维链，只展示摘要
 */
(function () {
  const TOKEN_KEY = 'qitujianyue_token';

  // 历史条目操作按钮内联 SVG（不依赖异步图标渲染，保证始终可见）
  // 第一个：重新审查（顺时针箭头）；第二个：删除（垃圾桶）
  const SVG_RELOAD = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="12" height="12"><path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/></svg>';
  const SVG_TRASH = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="12" height="12"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/><line x1="10" x2="10" y1="11" y2="17"/><line x1="14" x2="14" y1="11" y2="17"/></svg>';
  const SVG_WARN = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="12" height="12"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/></svg>';

  // 9 态状态机中文标签
  const STATUS_LABEL = {
    planning: '规划中',
    waiting_plan_approval: '待批准计划',
    executing: '执行中',
    waiting_tool_approval: '等待审批',
    generating: '生成产物',
    completed: '已完成',
    failed: '失败',
    paused: '已暂停',
    cancelled: '已取消',
    // 兼容旧状态
    awaiting_approval: '等待审批',
    stopped: '已取消',
  };

  // 终态：见到这些事件后关闭 SSE
  const TERMINAL_EVENT_TYPES = new Set([
    'run_completed', 'run_failed', 'run_cancelled', 'run_stopped',
  ]);

  const TOOL_LABEL = {
    ocr: '合同文本识别',
    extract: '关键字段抽取',
    law_search: '相关法条检索',
    risk_analyze: '风险条款分析',
    self_check: '反思自检',
    amount_report: '金额风险评估',
    final_report: '生成审查报告',
  };

  const TOOL_DESC = {
    ocr: { before: '正在识别合同文本，提取文档中的文字内容，请稍候', after: '合同文本识别完成，已提取合同原文' },
    extract: { before: '正在从合同文本中抽取岗位、薪资、期限等关键字段', after: '关键字段抽取完成，已提取合同要素信息' },
    law_search: { before: '正在检索相关法律法规，匹配适用的法条依据', after: '法条检索完成，已匹配相关法律依据' },
    risk_analyze: { before: '正在逐条分析合同风险条款，评估各项风险等级', after: '风险分析完成，已识别合同中的风险条款' },
    self_check: { before: '正在进行反思自检，复核分析结果的准确性和完整性', after: '自检完成，分析结果已复核确认' },
    amount_report: { before: '正在评估合同金额相关条款的风险情况', after: '金额风险评估完成' },
    final_report: { before: '正在汇总所有分析结果，生成合同审查报告', after: '审查报告已生成，可点击下方链接查看完整报告' },
  };

  const TOOL_ICON = {
    ocr: 'scan-text',
    extract: 'list-checks',
    law_search: 'book-open',
    risk_analyze: 'shield-alert',
    self_check: 'check-check',
    amount_report: 'circle-dollar-sign',
    final_report: 'file-text',
  };

  const MEMORY_KIND_LABEL = {
    run_context: '运行记忆',
    case_context: '案件上下文',
    cited_law: '引用法条',
  };

  function authHeader() {
    const token = localStorage.getItem(TOKEN_KEY);
    return token ? { 'Authorization': 'Bearer ' + token } : {};
  }

  function formatElapsed(ms) {
    if (!ms || ms < 0) ms = 0;
    const s = Math.floor(ms / 1000);
    if (s < 60) return s + 's';
    const m = Math.floor(s / 60);
    const rs = s % 60;
    if (m < 60) return m + 'm ' + rs + 's';
    const h = Math.floor(m / 60);
    return h + 'h ' + (m % 60) + 'm';
  }

  function escapeHtml(str) {
    if (str == null) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  // 轻量 Markdown 安全渲染：先整体转义防 XSS，再把 **粗体**/`代码`/#标题/-列表 转成 HTML，
  // 清掉孤立 * 号——用于 AI 追问回答，避免 ** 原样裸露
  function renderMarkdownLite(text) {
    if (text == null) return '';
    // 模型偶尔会把换行写成字面量 "\n"（反斜杠+n），先统一还原成真实换行
    let s = String(text);
    s = s.replace(/\\\\n/g, '\n').replace(/\\n/g, '\n').replace(/\\r/g, '\r');
    let html = escapeHtml(s);
    html = html.replace(/```[^\n]*\n?/g, '');                       // 去代码围栏 ```
    html = html.replace(/`([^`\n]+?)`/g, '<code style="background:color-mix(in srgb, var(--ac-primary) 12%, transparent);padding:1px 5px;border-radius:4px;font-size:12px;">$1</code>');
    html = html.replace(/^\s*#{1,6}\s*/gm, '');                     // 去标题 # 号
    html = html.replace(/\*\*([^*\n]+?)\*\*/g, '<strong>$1</strong>');
    html = html.replace(/__([^_\n]+?)__/g, '<strong>$1</strong>');
    html = html.replace(/(^|[^\n*])\*([^*\n]+?)\*(?!\*)/g, '$1<em>$2</em>');
    html = html.replace(/^\s*[-+]\s+/gm, '• ');                     // - 列表转圆点
    html = html.replace(/\*+/g, '').replace(/^\s*&gt;\s*/gm, '');   // 清残留 * 与引用符
    return html.replace(/\n/g, '<br>');
  }

  function getQueryParam(name) {
    const u = new URL(window.location.href);
    return u.searchParams.get(name);
  }

  const AgentConsole = {
    runId: null,
    state: null,
    sse: null,
    lastSeq: 0,
    toolCards: {}, // step_id → DOM element
    approvalCards: {}, // approval_id → DOM element
    planSteps: {}, // step_id → DOM element
    elapsedTimer: null,
    startedAtTs: null,
    historyList: [], // 最近 Run 列表
    // 事件回放状态（阶段3）
    replay: null, // {events, idx, timer, paused, barEl} 回放会话对象

    init() {
      this.bindUpload();
      // 渲染外层骨架（含左侧对话历史侧栏 + 右侧内容容器）
      this.renderShell();
      // 拉取对话历史
      this.renderHistorySidebar();
      // 检查 URL 是否带 run_id（刷新恢复场景）
      const restoreId = getQueryParam('run_id');
      if (restoreId) {
        this.restoreRun(restoreId);
      } else {
        this.showEmpty();
      }
      this.bindInput();
      // 页面卸载前主动关闭 SSE，避免浏览器中止连接产生 ERR_ABORTED 噪音
      window.addEventListener('beforeunload', () => this.stopSSE());
    },

    // ============ 外层骨架：左对话历史 + 右内容 ============
    renderShell() {
      const root = document.getElementById('agentConsole');
      if (!root) return;
      // 仅在尚未渲染过 shell 时渲染
      if (root.dataset.shellRendered === '1') return;
      root.dataset.shellRendered = '1';
      root.innerHTML = `
        <div class="ac-shell" id="acShell">
          <aside class="ac-history" id="acHistory">
            <div class="history-head">
              <a href="workbench.html" class="ac-back-btn" title="返回工作台首页">
                <i data-lucide="chevron-left"></i>
                <span>返回工作台</span>
              </a>
              <button class="ac-new-btn" id="acNewRunBtn" title="新建审查">
                <i data-lucide="plus"></i>
                <span>新建审查</span>
              </button>
              <button class="ac-collapse-btn" id="acCollapseBtn" title="收起侧栏">
                <i data-lucide="panel-left-close"></i>
                <span>收起</span>
              </button>
            </div>
            <div class="sidebar-tabs" id="acSidebarTabs">
              <button class="sidebar-tab active" data-tab="history" title="审查历史">
                <i data-lucide="history"></i><span>历史</span>
              </button>
              <button class="sidebar-tab" data-tab="compare" title="多份对比">
                <i data-lucide="git-compare"></i><span>对比</span>
              </button>
            </div>
            <div class="history-search" id="acHistorySearchWrap">
              <i data-lucide="search"></i>
              <input type="text" id="acHistorySearch" placeholder="搜索最近审查…" />
            </div>
            <div class="history-list" id="acHistoryList">
              <div class="history-loading">加载中…</div>
            </div>
            <div class="compare-actions" id="acCompareActions" style="display:none;">
              <span class="compare-selected" id="acCompareSelected">已选 0 份</span>
              <button class="ac-btn ac-btn-primary" id="acCompareStartBtn" disabled>
                <i data-lucide="git-compare"></i>开始对比
              </button>
            </div>
          </aside>
          <section class="ac-main" id="acMain">
            <!-- 右侧内容：showEmpty / renderConsole / restoreRun / renderCompareView 在此渲染 -->
          </section>
        </div>`;
      // 绑定新建审查按钮
      const newBtn = document.getElementById('acNewRunBtn');
      if (newBtn) {
        newBtn.addEventListener('click', () => this.startNewRun());
      }
      // 绑定侧栏收起/展开按钮
      const collapseBtn = document.getElementById('acCollapseBtn');
      if (collapseBtn) {
        collapseBtn.addEventListener('click', () => this.toggleSidebar());
      }
      // 绑定搜索
      const search = document.getElementById('acHistorySearch');
      if (search) {
        search.addEventListener('input', (e) => this.renderHistorySidebar(e.target.value));
      }
      // 绑定侧栏 Tab 切换
      document.querySelectorAll('.sidebar-tab').forEach((tab) => {
        tab.addEventListener('click', () => this.switchSidebarTab(tab.dataset.tab));
      });
      // 绑定对比开始按钮
      const cmpBtn = document.getElementById('acCompareStartBtn');
      if (cmpBtn) {
        cmpBtn.addEventListener('click', () => this.runCompare());
      }
      if (window.LucideIcon) LucideIcon.refresh();
    },

    // ============ 侧栏 Tab 切换 ============
    sidebarTab: 'history', // history / compare / reports
    compareSelected: new Set(), // 对比模式下选中的 run_id

    // 侧栏收起/展开
    toggleSidebar() {
      const shell = document.getElementById('acShell');
      const btn = document.getElementById('acCollapseBtn');
      if (!shell || !btn) return;
      const collapsed = shell.classList.toggle('collapsed');
      if (collapsed) {
        btn.innerHTML = '<i data-lucide="panel-left-open"></i><span>展开</span>';
        btn.title = '展开侧栏';
      } else {
        btn.innerHTML = '<i data-lucide="panel-left-close"></i><span>收起</span>';
        btn.title = '收起侧栏';
      }
      if (window.LucideIcon) LucideIcon.refresh(btn);
    },

    switchSidebarTab(tab) {
      this.sidebarTab = tab;
      document.querySelectorAll('.sidebar-tab').forEach((t) => {
        t.classList.toggle('active', t.dataset.tab === tab);
      });
      const searchWrap = document.getElementById('acHistorySearchWrap');
      const cmpActions = document.getElementById('acCompareActions');
      if (tab === 'history') {
        if (searchWrap) searchWrap.style.display = '';
        if (cmpActions) cmpActions.style.display = 'none';
        this.renderHistorySidebar();
      } else if (tab === 'compare') {
        if (searchWrap) searchWrap.style.display = '';
        if (cmpActions) cmpActions.style.display = 'flex';
        this.compareSelected = new Set();
        this.renderCompareSidebar();
      } else if (tab === 'reports') {
        if (searchWrap) searchWrap.style.display = 'none';
        if (cmpActions) cmpActions.style.display = 'none';
        this.renderReportsView();
      }
    },

    // 对比模式：侧栏列表带 checkbox
    renderCompareSidebar(keyword = '') {
      const listEl = document.getElementById('acHistoryList');
      if (!listEl) return;
      fetch('/pact-api/agent/runs/history?limit=100', { headers: authHeader() })
        .then((r) => r.json())
        .then((data) => {
          const items = (data.items || []).filter((it) => it.status === 'completed');
          const kw = (keyword || '').trim().toLowerCase();
          const filtered = kw
            ? items.filter((it) =>
                (it.goal || '').toLowerCase().includes(kw) ||
                (it.filename || '').toLowerCase().includes(kw))
            : items;
          if (!filtered.length) {
            listEl.innerHTML = '<div class="history-loading"><i data-lucide="git-compare" class="empty-state-icon"></i><div>暂无可对比的已完成 Run</div><div class="hint">完成至少 2 份合同审查后再来对比</div></div>';
            return;
          }
          listEl.innerHTML = filtered.map((it) => {
            const checked = this.compareSelected.has(it.run_id) ? 'checked' : '';
            const title = it.filename || it.goal || it.run_id;
            const riskBadge = (it.risk_score != null)
              ? `<span class="hi-risk hi-risk-${this.riskLevelClass(it.overall_risk)}">${escapeHtml(String(it.risk_score))}</span>`
              : '';
            return `<div class="history-item compare-item ${checked}" data-run-id="${escapeHtml(it.run_id)}">
              <div class="hi-row">
                <input type="checkbox" class="hi-check" data-run-id="${escapeHtml(it.run_id)}" ${checked} />
                <span class="hi-goal">${escapeHtml(this.truncate(title, 26))}</span>
                ${riskBadge}
              </div>
              <div class="hi-meta">
                <span class="hi-status">${escapeHtml(it.contract_type || '—')}</span>
                <span class="hi-time">${escapeHtml(this.formatRelative(it.created_at))}</span>
              </div>
            </div>`;
          }).join('');
          // 绑定 checkbox
          listEl.querySelectorAll('.hi-check').forEach((cb) => {
            cb.addEventListener('change', (e) => {
              e.stopPropagation();
              const rid = cb.dataset.runId;
              if (cb.checked) {
                if (this.compareSelected.size >= 5) {
                  cb.checked = false;
                  this.appendSystemGlobal('最多选择 5 份 Run 对比');
                  return;
                }
                this.compareSelected.add(rid);
              } else {
                this.compareSelected.delete(rid);
              }
              this.updateCompareSelected();
            });
          });
          if (window.LucideIcon) LucideIcon.refresh(listEl);
        })
        .catch((e) => {
          listEl.innerHTML = `<div class="history-loading">加载失败：${escapeHtml(e.message)}</div>`;
        });
    },

    updateCompareSelected() {
      const n = this.compareSelected.size;
      const sel = document.getElementById('acCompareSelected');
      const btn = document.getElementById('acCompareStartBtn');
      if (sel) sel.textContent = `已选 ${n} 份`;
      if (btn) btn.disabled = n < 2;
    },

    // 执行对比：调后端，渲染对比表
    runCompare() {
      if (this.compareSelected.size < 2) return;
      const runIds = Array.from(this.compareSelected);
      const main = document.getElementById('acMain');
      if (main) main.innerHTML = '<div class="console-empty"><div class="empty-upload"><h2>对比生成中…</h2><p class="sub">正在汇总 ' + runIds.length + ' 份 Run 的审查结果</p></div></div>';
      fetch('/pact-api/agent/runs/compare', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ run_ids: runIds }),
      })
        .then((r) => r.json())
        .then((data) => {
          if (data.error) throw new Error(data.error);
          this.renderCompareView(data.items || []);
        })
        .catch((e) => {
          this.renderCompareError(e.message);
        });
    },

    renderCompareError(msg) {
      const main = document.getElementById('acMain');
      if (main) main.innerHTML = `<div class="console-empty"><div class="empty-upload"><h2 style="color:var(--ac-fail)">对比失败</h2><p class="sub">${escapeHtml(msg)}</p></div></div>`;
    },

    // 渲染对比表格（第三阶段）
    renderCompareView(items) {
      const main = document.getElementById('acMain');
      if (!main) return;
      if (!items.length) {
        main.innerHTML = '<div class="console-empty"><div class="empty-upload"><h2>无对比数据</h2><p class="sub">请先选择至少 2 份 Run</p></div></div>';
        return;
      }
      // 计算各维度是否有差异（用于高亮）
      const riskScores = items.map((i) => i.risk_score);
      const risksDiffer = new Set(riskScores).size > 1;
      const contractTypes = items.map((i) => i.contract_type);
      const typesDiffer = new Set(contractTypes).size > 1;
      const clausesCounts = items.map((i) => i.clauses_count);
      const clausesDiffer = new Set(clausesCounts).size > 1;
      // 拼接所有引用法条做并集
      const allLaws = new Set();
      items.forEach((i) => (i.cited_laws || []).forEach((l) => allLaws.add(l)));
      const lawsList = Array.from(allLaws);

      const cols = items.length;
      main.innerHTML = `
        <div class="compare-view">
          <div class="compare-header">
            <h2><i data-lucide="git-compare"></i>多份合同审查对比</h2>
            <div class="compare-actions-top">
              <button class="ac-btn" id="acComparePrintBtn"><i data-lucide="printer"></i>导出对比报告</button>
              <button class="ac-btn" id="acCompareBackBtn"><i data-lucide="arrow-left"></i>返回</button>
            </div>
          </div>
          <div class="compare-table-wrap">
            <table class="compare-table">
              <thead>
                <tr>
                  <th class="dim-col">对比维度</th>
                  ${items.map((i) => `<th><div class="col-title">${escapeHtml(this.truncate(i.filename, 18))}</div><div class="col-sub">#${escapeHtml(i.run_id)}</div></th>`).join('')}
                </tr>
              </thead>
              <tbody>
                <tr class="${riskScores[0] != null && risksDiffer ? 'row-diff' : ''}">
                  <td class="dim-col">风险评分</td>
                  ${items.map((i) => `<td class="${risksDiffer ? 'cell-diff' : ''}"><span class="risk-score-val hi-risk hi-risk-${this.riskLevelClass(i.overall_risk)}">${i.risk_score != null ? escapeHtml(String(i.risk_score)) : '—'}</span></td>`).join('')}
                </tr>
                <tr class="${typesDiffer ? 'row-diff' : ''}">
                  <td class="dim-col">风险等级</td>
                  ${items.map((i) => `<td class="${typesDiffer ? 'cell-diff' : ''}">${escapeHtml(i.overall_risk || '—')}</td>`).join('')}
                </tr>
                <tr>
                  <td class="dim-col">合同类型</td>
                  ${items.map((i) => `<td>${escapeHtml(i.contract_type || '—')}</td>`).join('')}
                </tr>
                <tr class="${clausesDiffer ? 'row-diff' : ''}">
                  <td class="dim-col">条款数量</td>
                  ${items.map((i) => `<td class="${clausesDiffer ? 'cell-diff' : ''}">${escapeHtml(String(i.clauses_count || 0))}</td>`).join('')}
                </tr>
                <tr>
                  <td class="dim-col">审查耗时</td>
                  ${items.map((i) => `<td>${escapeHtml(formatElapsed(i.elapsed_ms || 0))}</td>`).join('')}
                </tr>
                <tr>
                  <td class="dim-col">Run 状态</td>
                  ${items.map((i) => `<td><span class="hi-dot ${this.statusDotClass(i.status)}"><i data-lucide="${this.statusIcon(i.status)}"></i></span>${escapeHtml(STATUS_LABEL[i.status] || i.status)}</td>`).join('')}
                </tr>
                <tr>
                  <td class="dim-col">创建时间</td>
                  ${items.map((i) => `<td class="cell-time">${escapeHtml(i.created_at || '—')}</td>`).join('')}
                </tr>
                <tr class="laws-row">
                  <td class="dim-col">引用法条</td>
                  ${items.map((i) => {
                    const laws = i.cited_laws || [];
                    return `<td class="cell-laws">${laws.length
                      ? laws.slice(0, 6).map((l) => `<div class="law-item">${escapeHtml(this.truncate(l, 30))}</div>`).join('') + (laws.length > 6 ? `<div class="law-more">+${laws.length - 6} 条</div>` : '')
                      : '<span class="cell-empty">无</span>'}</td>`;
                  }).join('')}
                </tr>
              </tbody>
            </table>
          </div>
          <div class="compare-footer">
            <span class="diff-legend"><span class="legend-dot diff"></span>差异项高亮</span>
            <span class="diff-legend">已对比 ${cols} 份 · 引用 ${lawsList.length} 条法条</span>
          </div>
        </div>`;
      const printBtn = document.getElementById('acComparePrintBtn');
      if (printBtn) printBtn.addEventListener('click', () => window.print());
      const backBtn = document.getElementById('acCompareBackBtn');
      if (backBtn) backBtn.addEventListener('click', () => this.switchSidebarTab('compare'));
      if (window.LucideIcon) LucideIcon.refresh(main);
    },

    // ============ 我的报告视图（第三阶段基础版，第五阶段完善） ============
    renderReportsView() {
      const main = document.getElementById('acMain');
      if (!main) return;
      main.innerHTML = '<div class="console-empty"><div class="empty-upload"><h2>加载报告中…</h2></div></div>';
      fetch('/pact-api/agent/reports?limit=100')
        .then((r) => {
          if (!r.ok) throw new Error('加载失败');
          return r.json();
        })
        .then((data) => {
          this.renderReportsList(data.items || []);
        })
        .catch((e) => {
          main.innerHTML = `<div class="console-empty"><div class="empty-upload"><h2 style="color:var(--ac-fail)">加载失败</h2><p class="sub">${escapeHtml(e.message)}</p></div></div>`;
        });
    },

    renderReportsList(items) {
      const main = document.getElementById('acMain');
      if (!main) return;
      if (!items.length) {
        main.innerHTML = `<div class="console-empty"><div class="empty-upload"><i data-lucide="file-text" class="empty-state-icon"></i><h2>暂无报告</h2><p class="sub">完成合同审查后，报告会出现在这里</p><button class="ac-btn ac-btn-primary" onclick="AgentConsole.switchSidebarTab('history')">去审查合同</button></div></div>`;
        return;
      }
      main.innerHTML = `
        <div class="reports-view">
          <div class="reports-header">
            <h2><i data-lucide="file-text"></i>我的报告</h2>
            <div class="reports-filter">
              <select id="acReportTypeFilter"><option value="">全部类型</option></select>
              <select id="acReportRiskFilter"><option value="">全部风险</option><option value="high">高风险</option><option value="mid">中风险</option><option value="low">低风险</option></select>
            </div>
          </div>
          <div class="reports-list" id="acReportsList"></div>
        </div>`;
      this._reportsData = items;
      this._renderReportRows(items);
      // 绑定筛选
      const tf = document.getElementById('acReportTypeFilter');
      const rf = document.getElementById('acReportRiskFilter');
      // 填充合同类型选项
      const types = Array.from(new Set(items.map((i) => i.contract_type).filter(Boolean)));
      if (tf) {
        types.forEach((t) => {
          const o = document.createElement('option');
          o.value = t; o.textContent = t;
          tf.appendChild(o);
        });
        tf.addEventListener('change', () => this._applyReportFilters());
      }
      if (rf) rf.addEventListener('change', () => this._applyReportFilters());
      if (window.LucideIcon) LucideIcon.refresh(main);
    },

    _applyReportFilters() {
      const tf = document.getElementById('acReportTypeFilter');
      const rf = document.getElementById('acReportRiskFilter');
      const typeVal = tf ? tf.value : '';
      const riskVal = rf ? rf.value : '';
      let filtered = this._reportsData || [];
      if (typeVal) filtered = filtered.filter((i) => i.contract_type === typeVal);
      if (riskVal) {
        filtered = filtered.filter((i) => this.riskLevelClass(i.overall_risk) === riskVal);
      }
      this._renderReportRows(filtered);
    },

    _renderReportRows(items) {
      const wrap = document.getElementById('acReportsList');
      if (!wrap) return;
      if (!items.length) {
        wrap.innerHTML = '<div class="reports-empty">无符合条件的报告</div>';
        return;
      }
      wrap.innerHTML = items.map((r) => {
        const riskClass = this.riskLevelClass(r.overall_risk);
        const fileId = r.file_id || '';
        const runId = r.run_id || '';
        const viewDetail = fileId
          ? `<a class="rc-act" data-act="view" href="result.html?file_id=${encodeURIComponent(fileId)}" target="_blank"><i data-lucide="eye"></i>查看详情</a>`
          : '<span class="rc-act disabled"><i data-lucide="eye"></i>查看详情</span>';
        const exportReport = fileId
          ? `<a class="rc-act" data-act="export" href="report.html?file_id=${encodeURIComponent(fileId)}" target="_blank"><i data-lucide="file-text"></i>导出报告</a>`
          : '<span class="rc-act disabled"><i data-lucide="file-text"></i>导出报告</span>';
        const askBtn = fileId
          ? `<a class="rc-act" data-act="ask" href="result.html?file_id=${encodeURIComponent(fileId)}#negotiation" target="_blank"><i data-lucide="message-circle"></i>继续追问</a>`
          : '<span class="rc-act disabled"><i data-lucide="message-circle"></i>继续追问</span>';
        const reanalyzeBtn = runId
          ? `<button class="rc-act" data-act="reanalyze" data-run-id="${escapeHtml(runId)}"><i data-lucide="refresh-cw"></i>重新分析</button>`
          : '<span class="rc-act disabled"><i data-lucide="refresh-cw"></i>重新分析</span>';
        return `<div class="report-card" data-file-id="${escapeHtml(fileId)}" data-run-id="${escapeHtml(runId)}">
          <div class="rc-head">
            <i data-lucide="file-text" class="rc-icon"></i>
            <div class="rc-title">${escapeHtml(r.filename || r.run_id || '未命名报告')}</div>
            <span class="hi-risk hi-risk-${riskClass}">${r.risk_score != null ? escapeHtml(String(r.risk_score)) : '—'}</span>
          </div>
          <div class="rc-meta">
            <span>${escapeHtml(r.contract_type || '未知类型')}</span>
            <span class="rc-risk-level">风险等级：${escapeHtml(r.overall_risk || '—')}</span>
            <span class="rc-time">${escapeHtml(this.formatRelative(r.created_at))}</span>
          </div>
          <div class="rc-actions">
            ${viewDetail}
            ${exportReport}
            ${askBtn}
            ${reanalyzeBtn}
          </div>
        </div>`;
      }).join('');
      // 绑定操作（仅 button 需要 JS 处理，a 标签原生跳转）
      wrap.querySelectorAll('.report-card [data-act="reanalyze"]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const runId = btn.dataset.runId;
          if (runId) {
            // 切换到历史 Tab 并加载该 Run，触发重新审查入口
            this.switchSidebarTab('history');
            this.switchRun(runId);
            this.appendSystemGlobal('已恢复该 Run，可使用"重试"按钮重新分析');
          }
        });
      });
      if (window.LucideIcon) LucideIcon.refresh(wrap);
    },

    // ============ 对话历史侧栏 ============
    // 第三阶段增强：使用 /runs/history 拉取带文件名/合同类型/风险评分的数据；
    // 每项 hover 显示"基于此合同重新审查"和"删除"按钮（删除需二次确认）。
    renderHistorySidebar(keyword = '') {
      const listEl = document.getElementById('acHistoryList');
      if (!listEl) return;
      // 阶段6：骨架屏占位，避免空白
      listEl.innerHTML = this.skeletonRows(4);
      fetch('/pact-api/agent/runs/history?limit=50', { headers: authHeader() })
        .then((r) => r.json())
        .then((data) => {
          this.historyList = data.items || [];
          const kw = (keyword || '').trim().toLowerCase();
          const filtered = kw
            ? this.historyList.filter((it) =>
                (it.goal || '').toLowerCase().includes(kw) ||
                (it.filename || '').toLowerCase().includes(kw))
            : this.historyList;
          if (!filtered.length) {
            listEl.innerHTML = '<div class="history-loading"><i data-lucide="history" class="empty-state-icon"></i><div>暂无历史 Run</div><div class="hint">点击上方"新建审查"上传合同开始</div></div>';
            return;
          }
          listEl.innerHTML = filtered.map((it) => {
            const active = it.run_id === this.runId ? 'active' : '';
            const dotClass = this.statusDotClass(it.status);
            const label = STATUS_LABEL[it.status] || it.status;
            const time = this.formatRelative(it.created_at);
            const title = it.filename || it.goal || it.run_id;
            const riskBadge = (it.risk_score != null)
              ? `<span class="hi-risk hi-risk-${this.riskLevelClass(it.overall_risk)}">${escapeHtml(String(it.risk_score))}</span>`
              : '';
            const contractType = it.contract_type
              ? `<span class="hi-contract-type">${escapeHtml(this.truncate(it.contract_type, 12))}</span>`
              : '';
            return `<div class="history-item ${active}" data-run-id="${escapeHtml(it.run_id)}" title="${escapeHtml(it.goal || '')}">
              <div class="hi-row">
                <span class="hi-dot ${dotClass}"><i data-lucide="${this.statusIcon(it.status)}"></i></span>
                <span class="hi-goal">${escapeHtml(this.truncate(title, 28))}</span>
                ${riskBadge}
              </div>
              <div class="hi-meta">
                <span class="hi-status">${escapeHtml(label)}</span>
                ${contractType}
                <span class="hi-time">${escapeHtml(time)}</span>
              </div>
              <div class="hi-actions">
                <button class="hi-act" data-act="clone" title="基于此合同重新审查">
                  ${SVG_RELOAD}
                </button>
                <button class="hi-act hi-act-danger" data-act="delete" title="删除此 Run">
                  ${SVG_TRASH}
                </button>
              </div>
            </div>`;
          }).join('');
          // 绑定点击（容器：点击空白区切换 Run，点击按钮走对应操作）
          listEl.querySelectorAll('.history-item').forEach((el) => {
            el.addEventListener('click', (e) => {
              // 若点的是操作按钮，交给按钮处理器
              const actBtn = e.target.closest('[data-act]');
              if (actBtn) {
                e.stopPropagation();
                const act = actBtn.dataset.act;
                const rid = el.dataset.runId;
                if (act === 'clone') {
                  this.cloneRun(rid);
                } else if (act === 'delete') {
                  this.deleteRun(rid, el);
                }
                return;
              }
              const rid = el.dataset.runId;
              if (rid && rid !== this.runId) {
                this.switchRun(rid);
              }
            });
          });
          if (window.LucideIcon) LucideIcon.refresh(listEl);
        })
        .catch((e) => {
          listEl.innerHTML = `<div class="history-loading">加载失败：${escapeHtml(e.message)}</div>`;
        });
    },

    // 更新历史侧栏高亮：清除旧 active，高亮当前 Run
    updateHistoryActive() {
      document.querySelectorAll('.history-item').forEach((el) => {
        const rid = el.dataset.runId;
        el.classList.toggle('active', rid === this.runId);
      });
    },

    riskLevelClass(overall) {
      if (!overall) return 'none';
      const o = String(overall).toLowerCase();
      if (o.includes('高') || o.includes('high')) return 'high';
      if (o.includes('中') || o.includes('mid')) return 'mid';
      if (o.includes('低') || o.includes('low')) return 'low';
      return 'none';
    },

    // 删除 Run（二次确认）
    deleteRun(runId, itemEl) {
      if (!runId) return;
      // 首次点击进入确认态
      if (!itemEl.classList.contains('confirm-delete')) {
        itemEl.classList.add('confirm-delete');
        const btn = itemEl.querySelector('[data-act="delete"]');
        if (btn) {
          btn.innerHTML = SVG_WARN;
          btn.title = '再点一次确认删除';
        }
        // 4 秒后自动取消确认态
        setTimeout(() => {
          if (itemEl.classList.contains('confirm-delete')) {
            itemEl.classList.remove('confirm-delete');
            const b = itemEl.querySelector('[data-act="delete"]');
            if (b) {
              b.innerHTML = SVG_TRASH;
              b.title = '删除此 Run';
            }
          }
        }, 4000);
        return;
      }
      // 二次确认：执行删除
      fetch('/pact-api/agent/runs/' + encodeURIComponent(runId), { method: 'DELETE' })
        .then((r) => {
          if (!r.ok) throw new Error('删除失败');
          // 若删的是当前 Run，切到空状态
          if (runId === this.runId) {
            this.startNewRun();
          }
          this.renderHistorySidebar();
        })
        .catch((e) => {
          this.appendSystem('删除 Run 失败：' + e.message);
          itemEl.classList.remove('confirm-delete');
        });
    },

    // 基于此合同重新审查（克隆为新 Run）
    cloneRun(runId) {
      if (!runId) return;
      fetch('/pact-api/agent/runs/' + encodeURIComponent(runId) + '/clone', { method: 'POST' })
        .then((r) => r.json())
        .then((data) => {
          if (!data.run_id) throw new Error('未返回 run_id');
          // 切换到新 Run
          this.switchRun(data.run_id);
        })
        .catch((e) => {
          this.appendSystem('克隆 Run 失败：' + e.message);
        });
    },

    statusDotClass(status) {
      if (['completed'].includes(status)) return 'dot-ok';
      if (['failed', 'cancelled', 'stopped'].includes(status)) return 'dot-fail';
      if (['waiting_plan_approval', 'waiting_tool_approval', 'awaiting_approval'].includes(status)) return 'dot-wait';
      return 'dot-run';
    },

    statusIcon(status) {
      if (['completed'].includes(status)) return 'check-circle-2';
      if (['failed', 'cancelled', 'stopped'].includes(status)) return 'x-circle';
      if (['waiting_plan_approval', 'waiting_tool_approval', 'awaiting_approval'].includes(status)) return 'clock';
      return 'loader';
    },

    formatRelative(iso) {
      if (!iso) return '';
      try {
        const t = new Date(iso).getTime();
        const diff = Date.now() - t;
        const m = Math.floor(diff / 60000);
        if (m < 1) return '刚刚';
        if (m < 60) return m + '分钟前';
        const h = Math.floor(m / 60);
        if (h < 24) return h + '小时前';
        const d = Math.floor(h / 24);
        if (d < 30) return d + '天前';
        return new Date(iso).toISOString().slice(0, 10);
      } catch (e) { return ''; }
    },

    truncate(s, n) {
      if (!s) return '';
      return s.length > n ? s.slice(0, n) + '…' : s;
    },

    // 阶段6：骨架屏 HTML（n 行占位）
    skeletonRows(n) {
      let html = '<div class="skeleton-list">';
      for (let i = 0; i < n; i++) {
        html += `<div class="skeleton-row">
          <div class="skeleton-circle"></div>
          <div class="skeleton-line${i % 2 ? ' short' : ''}"></div>
        </div>`;
      }
      html += '</div>';
      return html;
    },

    // 切换到指定 Run（先关闭当前 SSE；若处于回放，先清理回放）
    switchRun(runId) {
      if (this.replay) {
        this.stopReplayTimer();
        const bar = document.getElementById('acReplayBar');
        if (bar && bar.parentNode) bar.parentNode.removeChild(bar);
        this.replay = null;
      }
      this.stopSSE();
      this.runId = null;
      this.state = null;
      this.toolCards = {};
      this.approvalCards = {};
      this.planSteps = {};
      // 更新 URL
      window.history.replaceState({}, '', `?run_id=${encodeURIComponent(runId)}`);
      this.restoreRun(runId);
    },

    // 启动新 Run（取消 confirm，直接切换到空状态）
    startNewRun() {
      if (this.replay) {
        this.stopReplayTimer();
        const bar = document.getElementById('acReplayBar');
        if (bar && bar.parentNode) bar.parentNode.removeChild(bar);
        this.replay = null;
      }
      this.stopSSE();
      this.runId = null;
      this.state = null;
      if (window.location.search.includes('run_id')) {
        window.history.replaceState({}, '', window.location.pathname);
      }
      // 清除列表项 active（新建审查时无高亮）
      this.updateHistoryActive();
      this.showEmpty();
    },

    // ============ 空状态 ============
    showEmpty() {
      const main = document.getElementById('acMain');
      if (!main) {
        // shell 还没渲染（首次 init 顺序问题），先调用 renderShell
        this.renderShell();
      }
      const target = document.getElementById('acMain') || document.getElementById('agentConsole');
      if (!target) return;
      target.innerHTML = `
        <div class="console-empty">
          <div class="empty-upload">
            <h2>Agent 审查控制台</h2>
            <p class="sub">上传合同，Agent 自动规划审查流程，每个工具调用都可见、可审批、可追问。</p>
            <div class="upload-zone" id="acUploadZone">
              <i data-lucide="upload-cloud"></i>
              <p>点击或拖拽合同文件到此处</p>
              <p class="hint">支持 .pdf / .docx / .jpg / .png</p>
            </div>
            <input type="file" id="acFileInput" accept=".pdf,.docx,.jpg,.jpeg,.png" hidden>
          </div>
        </div>`;
      this.bindUploadZone();
      if (window.LucideIcon) LucideIcon.refresh();
    },

    bindUploadZone() {
      const zone = document.getElementById('acUploadZone');
      const input = document.getElementById('acFileInput');
      if (!zone || !input) return;
      zone.addEventListener('click', () => input.click());
      input.addEventListener('change', (e) => {
        if (e.target.files[0]) this.uploadAndCreateRun(e.target.files[0]);
      });
      zone.addEventListener('dragover', (e) => {
        e.preventDefault();
        zone.classList.add('dragover');
      });
      zone.addEventListener('dragleave', () => zone.classList.remove('dragover'));
      zone.addEventListener('drop', (e) => {
        e.preventDefault();
        zone.classList.remove('dragover');
        const f = e.dataTransfer.files[0];
        if (f) this.uploadAndCreateRun(f);
      });
    },

    bindUpload() {
      // 顶栏"新建审查"按钮（renderConsole 顶栏里的 + 按钮）
      document.addEventListener('click', (e) => {
        const t = e.target.closest('[data-ac-action="new-run"]');
        if (t) {
          e.preventDefault();
          this.startNewRun();
        }
      });
    },

    // ============ 上传 → 创建 Run ============
    async uploadAndCreateRun(file) {
      const root = document.getElementById('acMain') || document.getElementById('agentConsole');
      root.innerHTML = `<div class="console-empty"><div class="empty-upload"><h2>上传中…</h2><p class="sub">${escapeHtml(file.name)}</p></div></div>`;
      try {
        const fd = new FormData();
        fd.append('file', file);
        const r = await fetch('/pact-api/upload', {
          method: 'POST',
          headers: authHeader(),
          body: fd,
        });
        if (!r.ok) throw new Error('上传失败：' + r.status);
        const data = await r.json();
        this.createRun(data.file_id);
      } catch (e) {
        root.innerHTML = `<div class="console-empty"><div class="empty-upload"><h2 style="color:var(--ac-fail)">上传失败</h2><p class="sub">${escapeHtml(e.message)}</p><button class="ac-btn" onclick="AgentConsole.showEmpty()">重试</button></div></div>`;
      }
    },

    async createRun(fileId) {
      try {
        const r = await fetch('/pact-api/agent/runs', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...authHeader() },
          body: JSON.stringify({ file_id: fileId }),
        });
        if (!r.ok) throw new Error('创建 Run 失败：' + r.status);
        const data = await r.json();
        this.runId = data.run_id;
        this.state = data;
        this.toolCards = {};
        this.approvalCards = {};
        this.planSteps = {};
        this.lastSeq = 0;
        this.renderConsole(data);
        this.subscribeSSE(data.run_id, 0);
        // 把 run_id 写入 URL，方便刷新恢复
        window.history.replaceState({}, '', `?run_id=${encodeURIComponent(data.run_id)}`);
        // 刷新左侧对话历史侧栏，让新 Run 高亮
        this.renderHistorySidebar();
      } catch (e) {
        const root = document.getElementById('acMain') || document.getElementById('agentConsole');
        root.innerHTML = `<div class="console-empty"><div class="empty-upload"><h2 style="color:var(--ac-fail)">创建失败</h2><p class="sub">${escapeHtml(e.message)}</p><button class="ac-btn" onclick="AgentConsole.showEmpty()">重试</button></div></div>`;
      }
    },

    // ============ 刷新恢复：从 SQLite 拉历史 ============
    async restoreRun(runId) {
      const root = document.getElementById('acMain') || document.getElementById('agentConsole');
      root.innerHTML = `<div class="console-empty"><div class="empty-upload"><h2>恢复中…</h2><p class="sub">从历史记录加载 Run ${escapeHtml(runId)}</p></div></div>`;
      try {
        const r = await fetch('/pact-api/agent/runs/' + encodeURIComponent(runId));
        if (!r.ok) {
          this.showEmpty();
          this.appendSystemGlobal('Run 不存在：' + runId);
          return;
        }
        const data = await r.json();
        this.runId = data.run_id;
        this.state = data;
        this.toolCards = {};
        this.approvalCards = {};
        this.planSteps = {};
        this.lastSeq = 0;
        this.startedAtTs = Date.now() - (data.elapsed_ms || 0);
        // 更新历史侧栏高亮：清除旧 active，高亮当前 Run
        this.updateHistoryActive();
        this.renderConsole(data);
        const isTerminal = ['completed', 'failed', 'cancelled', 'stopped'].includes(data.status);
        // 先把已有的 plan / artifacts / cited_laws / cost 渲染出来
        if (data.plan && data.plan.length) {
          this.renderPlan(data.plan);
          // 标记各步骤状态
          Object.entries(data.steps_status || {}).forEach(([sid, st]) => {
            this.updatePlanStep(sid, st);
          });
        }
        (data.artifacts || []).forEach((a) => this.appendArtifactCard(a, false));
        this.state.cited_laws = data.cited_laws || [];
        this.state.tool_stats = data.tool_stats || {};
        this.state.cost = data.cost || {};
        this.renderInspector();
        this.renderMemory();
        if (isTerminal) {
          this.setStatusPill(data.status);
          this.updateElapsed(data.elapsed_ms);
          // 终态 Run：从 /events/history（JSON）拉取全部历史事件并同步重放到时间线
          // （不再用 fetch('/events') 打开 SSE 长连接，避免 ERR_ABORTED）
          this.replayTerminalEvents(runId);
          this.appendSystem(`Run 状态：${STATUS_LABEL[data.status] || data.status}（恢复）`);
          // 终态 Run：隐藏计划批准栏，进入只读浏览模式
          const approveBar = document.getElementById('acApproveBar');
          if (approveBar) approveBar.style.display = 'none';
        } else {
          // 还在运行：订阅 SSE 增量（EventSource 会自动带回 from_seq 重放历史）
          this.subscribeSSE(runId, this.lastSeq);
          // 若处于待批准计划态，显示批准栏
          if (data.status === 'waiting_plan_approval') {
            const approveBar = document.getElementById('acApproveBar');
            if (approveBar) approveBar.style.display = 'flex';
          }
        }
      } catch (e) {
        this.showEmpty();
        this.appendSystemGlobal('恢复失败：' + e.message);
      }
    },

    // 终态 Run：从 /events/history 拉取已持久化事件并同步重放到时间线
    // 与 startReplay 不同：这是"恢复现场"，一次性同步渲染，不带动画/进度条
    replayTerminalEvents(runId) {
      fetch(`/pact-api/agent/runs/${encodeURIComponent(runId)}/events/history`)
        .then((r) => r.json())
        .then((data) => {
          // 若用户已切换到其他 Run，丢弃结果
          if (this.runId !== runId) return;
          const events = (data.items || []).filter((e) => e.type !== 'heartbeat');
          // 同步重放：直接遍历 handleEvent（replay 模式跳过 SSE 副作用）
          events.forEach((evt) => this.handleEvent(evt, { replay: true }));
        })
        .catch((e) => {
          console.warn('重放终态事件失败', e);
        });
    },

    appendSystemGlobal(text) {
      // 在空状态下临时显示系统消息
      const root = document.getElementById('acMain') || document.getElementById('agentConsole');
      if (!root) return;
      let msg = root.querySelector('.ac-global-msg');
      if (!msg) {
        msg = document.createElement('div');
        msg.className = 'ac-global-msg';
        msg.style.cssText = 'padding:10px 20px;color:var(--ac-text-soft);font-size:12px;';
        root.appendChild(msg);
      }
      msg.textContent = text;
    },

    // ============ SSE 订阅 ============
    subscribeSSE(runId, fromSeq) {
      this.stopSSE();
      const url = `/pact-api/agent/runs/${encodeURIComponent(runId)}/events?from_seq=${fromSeq || 0}`;
      const es = new EventSource(url);
      this.sse = es;
      es.onmessage = (e) => {
        try {
          const evt = JSON.parse(e.data);
          if (evt.seq && evt.seq > this.lastSeq) this.lastSeq = evt.seq;
          this.handleEvent(evt);
        } catch (err) {
          console.warn('SSE 解析失败', err);
        }
      };
      es.onerror = () => {
        // EventSource 会自动重连，但重连时需要带上 last_seq
        // 关闭当前连接，下一帧用新 from_seq 重连
        if (es.readyState === EventSource.CLOSED) {
          // 已关闭（终态），不再重连
          return;
        }
        // 主动重连一次（带 from_seq）
        es.close();
        if (this.runId && this.state && !['completed', 'failed', 'cancelled', 'stopped'].includes(this.state.status)) {
          setTimeout(() => {
            if (this.sse === es) this.subscribeSSE(this.runId, this.lastSeq);
          }, 1500);
        }
      };
    },

    stopSSE() {
      if (this.sse) {
        this.sse.close();
        this.sse = null;
      }
      if (this.elapsedTimer) {
        clearInterval(this.elapsedTimer);
        this.elapsedTimer = null;
      }
    },

    // ============ 事件分发 ============
    // opts.replay=true 表示事件回放模式：跳过 SSE 重连/fetch 控制类副作用，只渲染时间线/计划/检查器
    handleEvent(evt, opts) {
      if (!evt || !evt.type) return;
      const replay = !!(opts && opts.replay);
      switch (evt.type) {
        case 'run_started':
          this.updateTopbar(evt);
          this.appendSystem(`Run 已启动：${evt.goal || ''}`);
          break;
        case 'plan_proposed':
          this.renderPlan(evt.plan || []);
          this.appendSystem('Agent 已生成审查计划，等待批准');
          break;
        case 'status_changed':
          this.setStatusPill(evt.status);
          if (this.state) this.state.status = evt.status;
          if (evt.status === 'executing') {
            this.appendSystem('计划已批准，开始执行');
          } else if (evt.status === 'generating') {
            this.appendSystem('工具调用完成，生成最终产物');
          }
          this.updateRunProgress();
          // 回放时不刷新侧栏（避免重复 fetch）
          if (!replay) this.renderHistorySidebar();
          break;
        case 'tool_call_started': {
          const toolName = TOOL_LABEL[evt.tool] || evt.tool || evt.step_id;
          const desc = TOOL_DESC[evt.tool];
          this.updatePlanStep(evt.step_id, 'running');
          this.appendSystem(desc ? desc.before : `正在执行${toolName}，请稍候`);
          this.appendToolCard(evt);
          break;
        }
        case 'tool_call_succeeded': {
          const toolName = TOOL_LABEL[evt.tool] || evt.tool || evt.step_id;
          const desc = TOOL_DESC[evt.tool];
          const dur = evt.duration_ms ? `，耗时 ${(evt.duration_ms / 1000).toFixed(1)} 秒` : '';
          const summary = evt.summary ? `。${evt.summary}` : '';
          this.updatePlanStep(evt.step_id, 'success', evt.summary);
          this.updateToolCard(evt.step_id, 'success', { summary: evt.summary, duration_ms: evt.duration_ms });
          this.appendSystem(desc ? `${desc.after}${dur}${summary}` : `${toolName} 已完成${dur}${summary}`);
          break;
        }
        case 'tool_call_failed': {
          const toolName = TOOL_LABEL[evt.tool] || evt.tool || evt.step_id;
          const desc = TOOL_DESC[evt.tool];
          this.updatePlanStep(evt.step_id, 'failed', evt.error);
          this.updateToolCard(evt.step_id, 'failed', { error: evt.error });
          this.appendSystem(desc ? `${desc.before}时遇到问题：${evt.error || '未知错误'}` : `${toolName} 执行遇到问题：${evt.error || '未知错误'}`);
          break;
        }
        case 'tool_call_skipped': {
          const toolName = TOOL_LABEL[evt.tool] || evt.tool || evt.step_id;
          const desc = TOOL_DESC[evt.tool];
          this.updatePlanStep(evt.step_id, 'skipped', evt.reason);
          this.updateToolCard(evt.step_id, 'skipped', { reason: evt.reason });
          this.appendSystem(desc ? `${desc.after}（已跳过${evt.reason ? '，' + evt.reason : ''}）` : `${toolName} 已跳过${evt.reason ? '，' + evt.reason : ''}`);
          break;
        }
        case 'approval_requested':
          this.setStatusPill('waiting_tool_approval');
          this.appendApprovalCard(evt);
          break;
        case 'approval_decided':
          this.updateApprovalCard(evt.approval_id, evt.decision);
          this.appendSystem(`审批已${evt.decision === 'approved' ? '通过' : '拒绝'}`);
          break;
        case 'artifact_ready':
          this.appendArtifactCard(evt.artifact);
          break;
        case 'user_message':
          this.appendUserMessage(evt.content);
          break;
        case 'agent_message':
          this.appendAgentMessage(evt);
          break;
        case 'run_completed':
          this.setStatusPill('completed');
          if (this.state) this.state.status = 'completed';
          this.updateElapsed(evt.elapsed_ms);
          this.updateRunProgress();
          if (evt.cost) {
            this.state.cost = evt.cost;
            this.renderInspector();
          }
          if (!replay) this.stopSSE();
          this.appendSystem(`Run 已完成，耗时 ${formatElapsed(evt.elapsed_ms)}`);
          this.refreshInspectorAll();
          this.renderMemory();
          if (!replay) this.renderHistorySidebar();
          break;
        case 'run_failed':
          this.setStatusPill('failed');
          if (this.state) this.state.status = 'failed';
          this.updateElapsed(evt.elapsed_ms);
          this.updateRunProgress();
          if (!replay) this.stopSSE();
          this.appendSystem(`Run 失败：${evt.error || ''}（失败步骤：${evt.failed_step || '—'}）`);
          this.refreshInspectorAll();
          if (!replay) this.renderHistorySidebar();
          break;
        case 'run_cancelled':
          this.setStatusPill('cancelled');
          if (this.state) this.state.status = 'cancelled';
          this.updateElapsed(evt.elapsed_ms);
          this.updateRunProgress();
          if (!replay) this.stopSSE();
          this.appendSystem('Run 已取消');
          this.refreshInspectorAll();
          if (!replay) this.renderHistorySidebar();
          break;
        case 'run_stopped':
          // 兼容旧事件
          this.setStatusPill('cancelled');
          this.updateElapsed(evt.elapsed_ms);
          if (!replay) this.stopSSE();
          this.appendSystem('Run 已停止');
          this.refreshInspectorAll();
          break;
        case 'heartbeat':
          // 忽略
          break;
      }
    },

    // ============ 渲染控制台骨架 ============
    renderConsole(state) {
      const root = document.getElementById('acMain') || document.getElementById('agentConsole');
      root.innerHTML = `
        <div class="console">
          <div class="console-topbar" id="acTopbar">
            <div class="topbar-goal">
              <span class="goal-label">目标</span>
              <span class="goal-text" id="acGoal">${escapeHtml(state.goal)}</span>
            </div>
            <div class="topbar-status">
              <span class="status-pill" id="acStatus" data-status="${state.status}">
                <span class="dot"></span>
                <span>${STATUS_LABEL[state.status] || state.status}</span>
              </span>
              <span class="topbar-elapsed" id="acElapsed">0s</span>
            </div>
            <div class="topbar-controls">
              <button class="ac-btn" data-ctl="pause" title="暂停"><i data-lucide="pause"></i>暂停</button>
              <button class="ac-btn" data-ctl="resume" title="继续" disabled><i data-lucide="play"></i>继续</button>
              <button class="ac-btn" data-ctl="stop" title="停止"><i data-lucide="square"></i>停止</button>
              <button class="ac-btn" data-ctl="cancel" title="取消"><i data-lucide="ban"></i>取消</button>
              <button class="ac-btn" data-replay="start" id="acReplayBtn" disabled title="回放该 Run 的事件流"><i data-lucide="play-circle"></i>回放</button>
              <button class="ac-btn ac-btn-primary" data-ac-action="new-run" title="新建审查"><i data-lucide="plus"></i>新建</button>
            </div>
          </div>
          <div class="ac-progress" id="acProgress" data-state="idle">
            <div class="ac-progress-track" id="acProgressTrack"></div>
            <div class="ac-progress-label" id="acProgressLabel">等待开始…</div>
          </div>
          <aside class="console-plan">
            <div class="panel-header">
              <span>计划</span>
              <span id="acPlanProgress" style="font-weight:500;color:var(--ac-text-soft);">0/0</span>
            </div>
            <div class="panel-body" id="acPlanBody">
              <div class="inspector-empty">等待 Agent 生成计划…</div>
            </div>
            <div class="plan-approve-bar" id="acApproveBar" style="display:none;">
              <button class="ac-btn ac-btn-primary" id="acApproveBtn"><i data-lucide="check"></i>批准</button>
              <button class="ac-btn" id="acRejectBtn"><i data-lucide="x"></i>拒绝</button>
            </div>
          </aside>
          <section class="console-timeline" id="acTimeline">
            <div class="timeline-toolbar">
              <select class="timeline-filter" id="acTimelineFilter" title="按类型筛选时间线">
                <option value="all">全部事件</option>
                <option value="user">用户消息</option>
                <option value="agent">Agent 消息</option>
                <option value="tool">工具调用</option>
                <option value="approval">审批</option>
                <option value="artifact">产物</option>
                <option value="system">系统</option>
              </select>
            </div>
            <div class="timeline-empty">Run 已创建，等待事件…</div>
          </section>
          <aside class="console-inspector" id="acInspector">
            <div class="inspector-tabs">
              <button class="inspector-tab" data-tab="info">信息</button>
              <button class="inspector-tab active" data-tab="laws">法条</button>
              <button class="inspector-tab" data-tab="memory">记忆</button>
              <button class="inspector-tab" data-tab="audit">审计</button>
            </div>
            <div class="inspector-panel">
              <!-- 信息面板 -->
              <div class="inspector-panel-content" data-tab="info">
                <div class="inspector-section">
                  <h4>用户信息</h4>
                  <div class="inspector-row"><span class="label">Run ID</span><span class="value" id="acRunId">${escapeHtml(state.run_id)}</span></div>
                  <div class="inspector-row"><span class="label">文件</span><span class="value" id="acFileId">${escapeHtml(state.file_id)}</span></div>
                </div>
                <div class="inspector-section" id="acCostSection">
                  <h4>成本与可观测</h4>
                  <div id="acCost"><div class="inspector-empty">暂无</div></div>
                </div>
                <div class="inspector-section">
                  <h4>工具调用统计</h4>
                  <div id="acToolStats"><div class="inspector-empty">暂无</div></div>
                </div>
                <div class="inspector-section">
                  <h4>产物</h4>
                  <div id="acArtifacts"><div class="inspector-empty">暂无</div></div>
                </div>
              </div>
              <!-- 法条面板（默认展开） -->
              <div class="inspector-panel-content active" data-tab="laws">
                <div class="inspector-section">
                  <h4>引用法条</h4>
                  <div class="inspector-law-list" id="acLaws"><div class="inspector-empty">暂无</div></div>
                </div>
              </div>
              <!-- 记忆面板 -->
              <div class="inspector-panel-content" data-tab="memory">
                <div class="inspector-section">
                  <h4>记忆</h4>
                  <div class="memory-tabs">
                    <button class="mem-tab active" data-mem-kind="run_context">运行</button>
                    <button class="mem-tab" data-mem-kind="case_context">案件</button>
                    <button class="mem-tab" data-mem-kind="cited_law">法条</button>
                  </div>
                  <div id="acMemory"><div class="inspector-empty">暂无</div></div>
                </div>
              </div>
              <!-- 审计面板 -->
              <div class="inspector-panel-content" data-tab="audit">
                <div class="inspector-section">
                  <h4>审计日志</h4>
                  <select class="audit-filter" id="acAuditFilter">
                    <option value="">全部类型</option>
                    <option value="run_created">Run 创建</option>
                    <option value="plan_approved">计划批准</option>
                    <option value="plan_rejected">计划拒绝</option>
                    <option value="approval_decided">审批决定</option>
                    <option value="run_controlled">运行控制</option>
                    <option value="tool_called">工具调用</option>
                    <option value="step_retried">步骤重试</option>
                    <option value="step_skipped">步骤跳过</option>
                    <option value="user_asked">用户追问</option>
                    <option value="run_retried">Run 重试</option>
                    <option value="run_completed">Run 完成</option>
                    <option value="run_failed">Run 失败</option>
                    <option value="memory_deleted">记忆删除</option>
                  </select>
                  <div class="audit-list" id="acAudit"><div class="inspector-empty">暂无</div></div>
                </div>
              </div>
            </div>
          </aside>
          <div class="console-input">
            <div class="input-wrap">
              <input type="text" id="acAskInput" placeholder="向 Agent 提问，基于当前 Run 上下文回答…" />
            </div>
            <button class="send-btn" id="acSendBtn" disabled><i data-lucide="send-horizontal"></i></button>
          </div>
        </div>`;
      this.bindTopbarControls();
      this.bindMemoryTabs();
      this.bindInput();
      this.bindAuditFilter();
      this.bindTimelineFilter();
      this.bindInspectorTabs();
      if (window.LucideIcon) LucideIcon.refresh();
      this.startElapsedTimer();
      // 默认加载运行记忆
      this.renderMemory('run_context');
      // 默认加载审计日志
      this.renderAudit();
      // 绑定回放按钮
      this.bindReplayControls();
      // 初始化审查进度条
      this.updateRunProgress();
    },

    // ============ 检查器 Tab 切换 ============
    currentInspectorTab: 'laws',
    bindInspectorTabs() {
      const root = document.querySelector('.console');
      if (!root) return;
      root.querySelectorAll('.inspector-tab').forEach((tab) => {
        tab.addEventListener('click', () => {
          const name = tab.dataset.tab;
          this.currentInspectorTab = name;
          root.querySelectorAll('.inspector-tab').forEach((t) => t.classList.toggle('active', t.dataset.tab === name));
          root.querySelectorAll('.inspector-panel-content').forEach((p) => p.classList.toggle('active', p.dataset.tab === name));
          // 切到记忆 tab 时加载
          if (name === 'memory') this.renderMemory(this.currentMemKind);
          // 切到审计 tab 时刷新
          if (name === 'audit') this.renderAudit();
          // 切到信息 tab 时刷新检查器
          if (name === 'info') this.renderInspector();
        });
      });
    },

    bindTopbarControls() {
      document.querySelectorAll('.console-topbar [data-ctl]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const action = btn.dataset.ctl;
          if (!this.runId) return;
          fetch('/pact-api/agent/runs/' + this.runId + '/control', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action }),
          }).then((r) => { if (!r.ok) throw r; }).catch((e) => console.warn('control fail', e));
        });
      });
    },

    // ============ 事件回放（阶段3） ============
    bindReplayControls() {
      const startBtn = document.getElementById('acReplayBtn');
      if (startBtn) {
        startBtn.addEventListener('click', () => {
          if (this.replay) return;
          if (!this.runId) return;
          this.startReplay();
        });
      }
    },

    startReplay() {
      if (!this.runId) return;
      const timeline = document.getElementById('acTimeline');
      if (!timeline) return;
      // 拉取全部历史事件
      fetch(`/pact-api/agent/runs/${encodeURIComponent(this.runId)}/events/history`)
        .then((r) => r.json())
        .then((data) => {
          const events = (data.items || []).filter((e) => e.type !== 'heartbeat');
          if (!events.length) {
            this.appendSystem('该 Run 没有可回放的事件');
            return;
          }
          this.enterReplayMode(events);
        })
        .catch((e) => {
          this.appendSystem('加载回放事件失败：' + e.message);
        });
    },

    // 进入只读回放模式
    enterReplayMode(events) {
      // 关闭 SSE 与计时器
      this.stopSSE();
      if (this.elapsedTimer) {
        clearInterval(this.elapsedTimer);
        this.elapsedTimer = null;
      }
      this.replay = {
        events,
        idx: 0,
        timer: null,
        paused: false,
        barEl: null,
      };
      // 进入只读模式：禁用输入框/审批/计划交互/顶栏控制按钮
      this.setReadonly(true);
      // 清空时间线（保留 toolbar），重新从头播放
      const timeline = document.getElementById('acTimeline');
      if (timeline) {
        timeline.querySelectorAll('.timeline-item, .timeline-empty').forEach((el) => el.remove());
      }
      this.toolCards = {};
      this.approvalCards = {};
      this.planSteps = {};
      // 重置计划面板到初始空状态
      const planBody = document.getElementById('acPlanBody');
      if (planBody) planBody.innerHTML = '<div class="inspector-empty">等待回放…</div>';
      const approveBar = document.getElementById('acApproveBar');
      if (approveBar) approveBar.style.display = 'none';
      // 渲染回放控制条
      this.renderReplayBar(events.length);
      // 启动定时器
      this.replay.timer = setInterval(() => this.replayTick(), 800);
      this.appendSystem('【回放开始】共 ' + events.length + ' 个事件');
    },

    renderReplayBar(total) {
      let bar = document.getElementById('acReplayBar');
      if (!bar) {
        bar = document.createElement('div');
        bar.id = 'acReplayBar';
        bar.className = 'replay-bar';
        const timeline = document.getElementById('acTimeline');
        // 作为 sticky 子元素插到 timeline 顶部，避免破坏 .console 网格布局
        if (timeline) {
          timeline.insertBefore(bar, timeline.firstChild);
        }
      }
      bar.innerHTML = `
        <span class="replay-label"><i data-lucide="play-circle"></i>事件回放</span>
        <button class="replay-btn" data-replay-act="pause" title="暂停/继续"><i data-lucide="pause"></i></button>
        <input type="range" class="replay-progress" min="0" max="${total}" value="0" />
        <span class="replay-time">0 / ${total}</span>
        <button class="replay-btn" data-replay-act="prev" title="上一步"><i data-lucide="step-back"></i></button>
        <button class="replay-btn" data-replay-act="next" title="下一步"><i data-lucide="step-forward"></i></button>
        <button class="replay-btn replay-exit" data-replay-act="exit" title="退出回放"><i data-lucide="x"></i>退出</button>`;
      this.replay.barEl = bar;
      // 绑定控制
      bar.querySelectorAll('[data-replay-act]').forEach((btn) => {
        btn.addEventListener('click', (e) => {
          e.preventDefault();
          const act = btn.dataset.replayAct;
          this.handleReplayAction(act);
        });
      });
      const slider = bar.querySelector('.replay-progress');
      if (slider) {
        slider.addEventListener('input', (e) => {
          const v = parseInt(e.target.value, 10);
          this.jumpReplay(v);
        });
      }
      if (window.LucideIcon) LucideIcon.refresh(bar);
    },

    replayTick() {
      if (!this.replay) return;
      if (this.replay.paused) return;
      if (this.replay.idx >= this.replay.events.length) {
        // 播放完毕
        this.stopReplayTimer();
        this.appendSystem('【回放结束】');
        // 切换暂停按钮为已结束状态
        const pauseBtn = this.replay.barEl && this.replay.barEl.querySelector('[data-replay-act="pause"]');
        if (pauseBtn) {
          pauseBtn.disabled = true;
        }
        return;
      }
      const evt = this.replay.events[this.replay.idx];
      this.handleEvent(evt, { replay: true });
      this.updateReplayProgress();
      this.replay.idx += 1;
    },

    updateReplayProgress() {
      if (!this.replay || !this.replay.barEl) return;
      const total = this.replay.events.length;
      const cur = this.replay.idx; // 已播放数量
      const slider = this.replay.barEl.querySelector('.replay-progress');
      if (slider) slider.value = cur;
      const time = this.replay.barEl.querySelector('.replay-time');
      if (time) time.textContent = `${cur} / ${total}`;
    },

    handleReplayAction(act) {
      if (!this.replay) return;
      if (act === 'pause') {
        this.replay.paused = !this.replay.paused;
        const btn = this.replay.barEl.querySelector('[data-replay-act="pause"]');
        if (btn) {
          btn.innerHTML = this.replay.paused
            ? '<i data-lucide="play"></i>'
            : '<i data-lucide="pause"></i>';
          if (window.LucideIcon) LucideIcon.refresh(btn);
        }
      } else if (act === 'prev') {
        if (this.replay.idx > 0) {
          this.replay.idx -= 1;
          this.replay.paused = true;
          this.replayFromStartTo(this.replay.idx + 1);
        }
      } else if (act === 'next') {
        // 手动前进一步：临时取消暂停
        this.replay.paused = false;
        this.replayTick();
        this.replay.paused = true;
      } else if (act === 'exit') {
        this.exitReplay();
      }
    },

    // 跳转到第 n 步（n 表示已播放数量）
    jumpReplay(n) {
      if (!this.replay) return;
      this.replay.paused = true;
      this.replayFromStartTo(n);
    },

    // 从头清空并重放到第 n 步（n 为已播放事件数量）
    replayFromStartTo(n) {
      const timeline = document.getElementById('acTimeline');
      if (timeline) {
        timeline.querySelectorAll('.timeline-item, .timeline-empty').forEach((el) => el.remove());
      }
      this.toolCards = {};
      this.approvalCards = {};
      this.planSteps = {};
      const planBody = document.getElementById('acPlanBody');
      if (planBody) planBody.innerHTML = '<div class="inspector-empty">等待回放…</div>';
      const approveBar = document.getElementById('acApproveBar');
      if (approveBar) approveBar.style.display = 'none';
      const target = Math.min(n, this.replay.events.length);
      for (let i = 0; i < target; i++) {
        this.handleEvent(this.replay.events[i], { replay: true });
      }
      this.replay.idx = target;
      this.updateReplayProgress();
    },

    stopReplayTimer() {
      if (this.replay && this.replay.timer) {
        clearInterval(this.replay.timer);
        this.replay.timer = null;
      }
    },

    exitReplay() {
      this.stopReplayTimer();
      const bar = document.getElementById('acReplayBar');
      if (bar && bar.parentNode) bar.parentNode.removeChild(bar);
      this.replay = null;
      // 解除只读
      this.setReadonly(false);
      // 恢复 Run 真实状态：重新从持久化加载
      if (this.runId) {
        this.restoreRun(this.runId);
      }
    },

    // 只读模式开关：禁用/恢复输入框、审批按钮、顶栏控制按钮、回放按钮
    setReadonly(readonly) {
      const input = document.getElementById('acAskInput');
      const sendBtn = document.getElementById('acSendBtn');
      const approveBtn = document.getElementById('acApproveBtn');
      const rejectBtn = document.getElementById('acRejectBtn');
      const replayBtn = document.getElementById('acReplayBtn');
      if (input) input.disabled = readonly;
      if (sendBtn) sendBtn.disabled = readonly;
      if (approveBtn) approveBtn.disabled = readonly;
      if (rejectBtn) rejectBtn.disabled = readonly;
      document.querySelectorAll('.console-topbar [data-ctl]').forEach((b) => {
        b.disabled = readonly;
      });
      if (replayBtn) replayBtn.disabled = readonly;
    },

    bindInput() {
      const input = document.getElementById('acAskInput');
      const btn = document.getElementById('acSendBtn');
      if (!input || !btn) return;
      const send = () => {
        const q = input.value.trim();
        if (!q || !this.runId) return;
        btn.disabled = true;
        input.value = '';
        // 立即渲染用户消息（不等 SSE）
        this.appendUserMessage(q);
        // 「正在思考中」占位气泡，收到响应后移除
        this.appendTimeline(
          '<div class="timeline-item-header"><span class="role-tag agent">助手</span></div>' +
          '<div class="tl-message agent-msg ask-thinking"><span class="thinking-text">正在思考中</span><span class="thinking-dots"><i></i><i></i><i></i></span></div>',
          true, 'agent'
        );
        fetch('/pact-api/agent/runs/' + this.runId + '/ask', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question: q }),
        })
          .then((r) => r.json())
          .then((data) => {
            if (data.error) {
              this.appendSystem('追问失败：' + data.error);
            } else if (data.answer) {
              // SSE 可能已关闭（Run 已完成），直接从 HTTP 响应渲染
              const evt = {
                content: data.answer,
                reasoning: data.reasoning || null,
                raw_context: data.raw_context || null,
              };
              this.appendAgentMessage(evt);
            }
            this.renderMemory(this.currentMemKind);
          })
          .catch((e) => this.appendSystem('追问网络错误：' + e.message))
          .finally(() => {
            // 移除思考中占位
            document.querySelectorAll('#acTimeline .ask-thinking').forEach((el) => {
              const item = el.closest('.timeline-item');
              if (item) item.remove(); else el.remove();
            });
            btn.disabled = false;
          });
      };
      btn.addEventListener('click', send);
      input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
          e.preventDefault();
          send();
        }
      });
    },

    bindMemoryTabs() {
      document.querySelectorAll('.mem-tab').forEach((tab) => {
        tab.addEventListener('click', () => {
          document.querySelectorAll('.mem-tab').forEach((t) => t.classList.remove('active'));
          tab.classList.add('active');
          this.renderMemory(tab.dataset.memKind);
        });
      });
    },

    bindAuditFilter() {
      const sel = document.getElementById('acAuditFilter');
      if (!sel) return;
      sel.addEventListener('change', () => this.renderAudit(sel.value));
    },

    // ============ 审计日志 ============
    auditActionLabel: {
      run_created: 'Run 创建',
      plan_approved: '计划批准',
      plan_rejected: '计划拒绝',
      approval_decided: '审批决定',
      run_controlled: '运行控制',
      tool_called: '工具调用',
      step_retried: '步骤重试',
      step_skipped: '步骤跳过',
      user_asked: '用户追问',
      run_retried: 'Run 重试',
      run_completed: 'Run 完成',
      run_failed: 'Run 失败',
      memory_deleted: '记忆删除',
    },

    renderAudit(action) {
      const wrap = document.getElementById('acAudit');
      if (!wrap || !this.runId) return;
      wrap.innerHTML = '<div class="inspector-empty">加载中…</div>';
      const url = `/pact-api/agent/runs/${encodeURIComponent(this.runId)}/audit` +
        (action ? `?action=${encodeURIComponent(action)}` : '');
      fetch(url)
        .then((r) => r.json())
        .then((data) => {
          const items = data.items || [];
          if (!items.length) {
            wrap.innerHTML = '<div class="inspector-empty">暂无审计记录</div>';
            return;
          }
          wrap.innerHTML = items.map((a) => {
            const opClass = `audit-op-${a.operator}`;
            const label = this.auditActionLabel[a.action] || a.action;
            const meta = a.metadata && Object.keys(a.metadata).length
              ? `<div class="audit-meta">${escapeHtml(JSON.stringify(a.metadata).slice(0, 200))}</div>`
              : '';
            const target = a.target ? `→ ${escapeHtml(a.target)}` : '';
            const result = a.result ? `<span class="audit-result">${escapeHtml(a.result)}</span>` : '';
            return `<div class="audit-item ${opClass}">
              <div class="audit-head">
                <span class="audit-action">${escapeHtml(label)}</span>
                <span class="audit-target">${target}</span>
                ${result}
              </div>
              <div class="audit-foot">
                <span class="audit-operator">${escapeHtml(a.operator)}</span>
                <span class="audit-time">${escapeHtml(a.created_at || '')}</span>
              </div>
              ${meta}
            </div>`;
          }).join('');
        })
        .catch((e) => {
          wrap.innerHTML = `<div class="inspector-empty">加载失败：${escapeHtml(e.message)}</div>`;
        });
    },

    // ============ 顶栏更新 ============
    updateTopbar(state) {
      const goalEl = document.getElementById('acGoal');
      if (goalEl && state.goal) goalEl.textContent = state.goal;
      this.setStatusPill(state.status);
    },

    setStatusPill(status) {
      const pill = document.getElementById('acStatus');
      if (!pill) return;
      pill.dataset.status = status;
      pill.querySelector('span:last-child').textContent = STATUS_LABEL[status] || status;
      // 控制按钮启用状态
      const pauseBtn = document.querySelector('[data-ctl="pause"]');
      const resumeBtn = document.querySelector('[data-ctl="resume"]');
      const stopBtn = document.querySelector('[data-ctl="stop"]');
      const cancelBtn = document.querySelector('[data-ctl="cancel"]');
      const sendBtn = document.getElementById('acSendBtn');
      const replayBtn = document.getElementById('acReplayBtn');
      const activeStates = ['executing', 'planning', 'waiting_plan_approval'];
      if (pauseBtn) pauseBtn.disabled = !activeStates.includes(status);
      if (resumeBtn) resumeBtn.disabled = status !== 'paused';
      const canStop = ['planning', 'waiting_plan_approval', 'executing', 'waiting_tool_approval', 'paused', 'awaiting_approval'].includes(status);
      if (stopBtn) stopBtn.disabled = !canStop;
      if (cancelBtn) cancelBtn.disabled = ['completed', 'failed', 'cancelled', 'stopped'].includes(status);
      const canAsk = ['executing', 'waiting_tool_approval', 'awaiting_approval', 'paused', 'completed', 'failed'].includes(status);
      if (sendBtn) sendBtn.disabled = !canAsk;
      // 阶段3：终态 Run 才允许回放（不在回放中时）
      const isTerminal = ['completed', 'failed', 'cancelled', 'stopped'].includes(status);
      if (replayBtn) replayBtn.disabled = !isTerminal || !!this.replay;
    },

    startElapsedTimer() {
      if (this.elapsedTimer) clearInterval(this.elapsedTimer);
      this.elapsedTimer = setInterval(() => {
        const el = document.getElementById('acElapsed');
        if (!el || !this.state) return;
        if (['completed', 'failed', 'cancelled', 'stopped'].includes(this.state.status)) return;
        if (this.startedAtTs) {
          const ms = Date.now() - this.startedAtTs;
          el.textContent = formatElapsed(ms);
        }
      }, 1000);
    },

    updateElapsed(ms) {
      const el = document.getElementById('acElapsed');
      if (el) el.textContent = formatElapsed(ms);
    },

    // ============ 计划面板 ============
    renderPlan(plan) {
      const body = document.getElementById('acPlanBody');
      if (!body) return;
      body.innerHTML = '';
      this.planSteps = {};
      plan.forEach((step) => {
        const div = document.createElement('div');
        div.className = 'plan-step';
        div.dataset.status = step.status || 'pending';
        div.dataset.stepId = step.id;
        const approvalTag = step.needs_approval
          ? '<span class="step-approval-tag">需审批</span>'
          : '';
        div.innerHTML = `
          <div class="step-icon"><i data-lucide="${this.stepIcon(step.status)}"></i></div>
          <div class="step-main">
            <div class="step-title">${escapeHtml(step.title)}</div>
            <div class="step-summary"></div>
            ${approvalTag}
            <div class="step-detail" style="display:none;">
              <div class="step-detail-row"><span>步骤ID</span><code>${escapeHtml(step.id)}</code></div>
              <div class="step-detail-row"><span>工具</span><code>${escapeHtml(step.tool || step.id)}</code></div>
              <div class="step-detail-row"><span>状态</span><span>${escapeHtml(step.status || 'pending')}</span></div>
              ${step.needs_approval ? '<div class="step-detail-row"><span>需审批</span><span class="tag-warn">是</span></div>' : ''}
            </div>
          </div>`;
        body.appendChild(div);
        this.planSteps[step.id] = div;
        // 点击展开/收起详情
        div.addEventListener('click', (e) => {
          // 不响应按钮内部点击
          if (e.target.closest('button')) return;
          const detail = div.querySelector('.step-detail');
          if (detail) {
            const visible = detail.style.display !== 'none';
            detail.style.display = visible ? 'none' : 'block';
            div.classList.toggle('expanded', !visible);
          }
        });
      });
      const bar = document.getElementById('acApproveBar');
      if (bar) bar.style.display = 'flex';
      const approveBtn = document.getElementById('acApproveBtn');
      const rejectBtn = document.getElementById('acRejectBtn');
      if (approveBtn) approveBtn.onclick = () => this.approvePlan();
      if (rejectBtn) rejectBtn.onclick = () => this.rejectPlan();
      this.updatePlanProgress();
      if (window.LucideIcon) LucideIcon.refresh();
    },

    stepIcon(status) {
      if (status === 'success') return 'check';
      if (status === 'failed') return 'x';
      if (status === 'skipped') return 'minus';
      if (status === 'running') return 'loader';
      return 'circle';
    },

    updatePlanStep(stepId, status, summary) {
      const el = this.planSteps[stepId];
      if (!el) return;
      el.dataset.status = status;
      const icon = el.querySelector('.step-icon i');
      if (icon) {
        icon.setAttribute('data-lucide', this.stepIcon(status));
        if (window.LucideIcon) LucideIcon.refresh(el);
      }
      if (summary) {
        const sEl = el.querySelector('.step-summary');
        if (sEl) sEl.textContent = summary;
      }
      this.updatePlanProgress();
    },

    updatePlanProgress() {
      const total = Object.keys(this.planSteps).length;
      let done = 0;
      Object.values(this.planSteps).forEach((el) => {
        if (['success', 'skipped', 'failed'].includes(el.dataset.status)) done++;
      });
      const el = document.getElementById('acPlanProgress');
      if (el) el.textContent = done + '/' + total;
      // 计划一旦批准/拒绝，隐藏 approve bar
      if (done > 0) {
        const bar = document.getElementById('acApproveBar');
        if (bar) bar.style.display = 'none';
      }
      this.updateRunProgress();
    },

    // ============ 审查进度条（顶栏下方通栏） ============
    // 根据计划步骤状态 + Run 状态计算进度，让用户一眼看出"审查开始了没有、走到哪一步"
    updateRunProgress() {
      const bar = document.getElementById('acProgress');
      const track = document.getElementById('acProgressTrack');
      const label = document.getElementById('acProgressLabel');
      if (!bar || !track || !label) return;
      const steps = Object.entries(this.planSteps || {});
      const total = steps.length;
      let done = 0, runningTitle = null, failedTitle = null;
      steps.forEach(([, el]) => {
        const st = el.dataset.status;
        if (st === 'success' || st === 'skipped') done++;
        else if (st === 'failed') { done++; failedTitle = el.querySelector('.step-title')?.textContent || ''; }
        else if (st === 'running') runningTitle = el.querySelector('.step-title')?.textContent || '';
      });
      const status = (this.state && this.state.status) || '';
      let pct = total ? Math.round((done / total) * 100) : 0;
      let state = 'idle';
      let text = '等待开始…';
      let spinner = false;
      if (status === 'completed') {
        state = 'done'; pct = 100; text = `审查完成，共 ${total} 步`;
      } else if (status === 'failed') {
        state = 'failed'; text = `执行失败${failedTitle ? '：' + failedTitle : ''}（${done}/${total} 步）`;
      } else if (status === 'cancelled' || status === 'stopped') {
        state = 'idle'; text = `已取消（已完成 ${done}/${total} 步）`;
      } else if (runningTitle) {
        state = 'running'; spinner = true;
        text = `正在执行：${runningTitle}（第 ${done + 1}/${total} 步）`;
      } else if (status === 'planning') {
        state = 'running'; spinner = true; pct = 2;
        text = '审查已开始，正在制定审查计划…';
      } else if (status === 'waiting_plan_approval') {
        state = 'wait'; pct = 5;
        text = '审查计划已生成，点击左侧「批准」后开始执行';
      } else if (status === 'waiting_tool_approval') {
        state = 'wait'; spinner = false;
        text = `等待审批后继续（已完成 ${done}/${total} 步）`;
      } else if (status === 'executing' || status === 'generating') {
        state = 'running'; spinner = true;
        text = total ? `进行中（已完成 ${done}/${total} 步）` : '进行中…';
      } else if (total > 0 && done > 0) {
        state = 'running';
        text = `进行中（已完成 ${done}/${total} 步）`;
      }
      bar.dataset.state = state;
      track.style.width = pct + '%';
      label.innerHTML = (spinner ? '<span class="prog-spinner"></span>' : '') + escapeHtml(text);
    },

    approvePlan() {
      if (!this.runId) return;
      fetch('/pact-api/agent/runs/' + this.runId + '/plan/approve', { method: 'POST' })
        .then((r) => { if (!r.ok) throw r; })
        .catch((e) => this.appendSystem('批准失败：' + e.message));
    },

    rejectPlan() {
      if (!this.runId) return;
      fetch('/pact-api/agent/runs/' + this.runId + '/plan/reject', { method: 'POST' })
        .then((r) => { if (!r.ok) throw r; })
        .catch((e) => this.appendSystem('拒绝失败：' + e.message));
    },

    // ============ 时间线 ============
    // 阶段6：时间线类型筛选映射
    timelineFilterType: 'all', // all / user / agent / tool / approval / artifact / system

    appendTimeline(html, scroll = true, type = 'system') {
      const tl = document.getElementById('acTimeline');
      if (!tl) return;
      // 移除空状态提示
      const empty = tl.querySelector('.timeline-empty');
      if (empty) empty.remove();
      const div = document.createElement('div');
      div.className = 'timeline-item';
      div.dataset.type = type;
      // 应用当前筛选
      if (this.timelineFilterType !== 'all' && type !== this.timelineFilterType) {
        div.style.display = 'none';
      }
      div.innerHTML = html;
      tl.appendChild(div);
      if (scroll) tl.scrollTop = tl.scrollHeight;
      if (window.LucideIcon) LucideIcon.refresh(div);
      // 点击时间线条目切换 expand 状态（高亮边框，不影响内部按钮交互）
      div.addEventListener('click', (e) => {
        if (e.target.closest('button, a, textarea, .tool-raw, .approval-modify, .step-detail')) return;
        div.classList.toggle('expanded');
      });
    },

    applyTimelineFilter(type) {
      this.timelineFilterType = type;
      const tl = document.getElementById('acTimeline');
      if (!tl) return;
      tl.querySelectorAll('.timeline-item').forEach((el) => {
        if (type === 'all' || el.dataset.type === type) {
          el.style.display = '';
        } else {
          el.style.display = 'none';
        }
      });
    },

    bindTimelineFilter() {
      const sel = document.getElementById('acTimelineFilter');
      if (!sel) return;
      sel.addEventListener('change', (e) => this.applyTimelineFilter(e.target.value));
    },

    appendSystem(text) {
      this.appendTimeline(`
        <div class="tl-system">
          <i data-lucide="info"></i>
          <span>${escapeHtml(text)}</span>
        </div>`, true, 'system');
    },

    appendUserMessage(text) {
      this.appendTimeline(`
        <div class="timeline-item-header"><span class="role-tag user">用户</span></div>
        <div class="tl-message user-msg">${escapeHtml(text)}</div>`, true, 'user');
    },

    // 追问回答渲染（DeepSeek 风格）：顶部灰色「已深度思考（用时 X 秒）」折叠面板，
    // 展开后内嵌「原始数据（JSON）」二级折叠；正文 answer 在下方正常渲染
    appendAgentMessage(evt) {
      const content = typeof evt === 'string' ? evt : (evt.content || '');
      const reasoning = typeof evt === 'object' ? (evt.reasoning || null) : null;
      const rawCtx = typeof evt === 'object' ? (evt.raw_context || null) : null;

      let thinkHtml = '';
      if (reasoning) {
        const secs = rawCtx && typeof rawCtx.reasoning_seconds === 'number' ? rawCtx.reasoning_seconds : null;
        const thinkTitle = secs != null ? `已深度思考（用时 ${secs} 秒）` : '已深度思考';
        const rawJson = rawCtx ? JSON.stringify(rawCtx, null, 2) : '';
        thinkHtml = `
          <details class="ai-reason-raw ask-reason ds-think" style="margin:2px 0 8px;">
            <summary><i data-lucide="brain"></i>${escapeHtml(thinkTitle)} <span style="margin-left:4px;color:var(--ac-text-soft);font-size:11px;">展开查看思考过程</span></summary>
            <div class="ai-reasoning-body" style="margin:8px 0;">${renderMarkdownLite(reasoning)}</div>
            ${rawJson ? `<details class="ai-reason-raw">
              <summary><i data-lucide="braces"></i>原始数据（JSON）</summary>
              <pre>${escapeHtml(rawJson)}</pre>
            </details>` : ''}
          </details>`;
      } else if (rawCtx) {
        // 有原始数据但无 reasoning（兜底场景）：只展示原始数据
        thinkHtml = `
          <details class="ai-reason-raw ask-reason ds-think" style="margin:2px 0 8px;">
            <summary><i data-lucide="braces"></i>原始数据（JSON）</summary>
            <pre>${escapeHtml(JSON.stringify(rawCtx, null, 2))}</pre>
          </details>`;
      }

      this.appendTimeline(`
        <div class="timeline-item-header"><span class="role-tag agent">Agent</span></div>
        ${thinkHtml}
        <div class="tl-message">${renderMarkdownLite(content)}</div>`, true, 'agent');
    },

    appendToolCard(evt) {
      const stepId = evt.step_id;
      const tool = evt.tool || stepId;
      const title = evt.title || TOOL_LABEL[tool] || tool;
      const icon = TOOL_ICON[tool] || 'wrench';
      const html = `
        <div class="tl-tool-card" data-status="running" data-step-id="${escapeHtml(stepId)}">
          <div class="tool-head">
            <div class="tool-icon"><i data-lucide="${icon}"></i></div>
            <div class="tool-title">${escapeHtml(title)}</div>
            <div class="tool-status">执行中…</div>
          </div>
          <div class="tool-summary"></div>
          <div class="tool-actions" style="display:none;">
            <button class="ac-btn ac-btn-sm" data-tool-act="retry" data-step-id="${escapeHtml(stepId)}"><i data-lucide="rotate-cw"></i>重试</button>
            <button class="ac-btn ac-btn-sm" data-tool-act="skip" data-step-id="${escapeHtml(stepId)}"><i data-lucide="skip-forward"></i>跳过</button>
            <button class="ac-btn ac-btn-sm" data-tool-act="raw" data-step-id="${escapeHtml(stepId)}"><i data-lucide="code"></i>原始输出</button>
          </div>
          <div class="tool-raw" style="display:none;"></div>
        </div>`;
      this.appendTimeline(html, true, 'tool');
      // 记录卡片 DOM
      const tl = document.getElementById('acTimeline');
      const card = tl.querySelector(`.tl-tool-card[data-step-id="${CSS.escape(stepId)}"]`);
      if (card) {
        this.toolCards[stepId] = card;
        // 绑定按钮
        card.querySelectorAll('[data-tool-act]').forEach((btn) => {
          btn.addEventListener('click', () => {
            const act = btn.dataset.toolAct;
            const sid = btn.dataset.stepId;
            this.handleToolAction(act, sid);
          });
        });
      }
    },

    handleToolAction(act, stepId) {
      if (!this.runId) return;
      if (act === 'raw') {
        // 查看原始输出：从 SQLite 拉取
        fetch(`/pact-api/agent/runs/${encodeURIComponent(this.runId)}/tool_calls/${encodeURIComponent(stepId)}/raw`)
          .then((r) => r.json())
          .then((data) => {
            const card = this.toolCards[stepId];
            if (!card) return;
            const raw = card.querySelector('.tool-raw');
            if (raw) {
              const visible = raw.style.display !== 'none';
              if (visible) {
                raw.style.display = 'none';
              } else {
                raw.style.display = 'block';
                const obj = data.raw_output || data.summary || data.error || {};
                if (obj.ai_reasoning) {
                  // 风险分析类工具：展示 AI 的真实思考过程（而非 JSON 代码结构）
                  raw.style.maxHeight = '480px';
                  raw.innerHTML = this.renderAiReasoning(obj);
                  const rawBtn = card.querySelector('[data-tool-act="raw"]');
                  if (rawBtn) rawBtn.innerHTML = '<i data-lucide="brain"></i>AI 思考过程';
                  if (window.LucideIcon) LucideIcon.refresh(raw);
                  if (rawBtn && window.LucideIcon) LucideIcon.refresh(rawBtn);
                } else {
                  raw.style.maxHeight = '240px';
                  raw.innerHTML = `<pre>${escapeHtml(JSON.stringify(obj, null, 2))}</pre>`;
                }
              }
            }
          })
          .catch((e) => this.appendSystem('获取原始输出失败：' + e.message));
        return;
      }
      // retry / skip
      const url = `/pact-api/agent/runs/${encodeURIComponent(this.runId)}/steps/${encodeURIComponent(stepId)}/${act}`;
      fetch(url, { method: 'POST' })
        .then((r) => { if (!r.ok) throw r; })
        .then(() => this.appendSystem(`步骤 ${stepId} 已${act === 'retry' ? '重试' : '跳过'}`))
        .catch((e) => this.appendSystem(`步骤${act}失败：` + e.message));
    },

    /** 把工具原始输出渲染为人类可读的「AI 思考过程」面板（通用，兼容无结论字段的步骤） */
    renderAiReasoning(obj) {
      const levelMap = { high: '高风险', mid: '中风险', low: '低风险' };
      const levelColor = { '高': '#E63946', '中': '#F4A261', '低': '#2A9D8F' };
      const riskColor = levelColor[obj.overall_risk] || 'var(--ac-primary, #6366f1)';
      const clauses = Array.isArray(obj.clauses) ? obj.clauses : [];
      const clausesHtml = clauses.map((c) => {
        const lvl = levelMap[c.risk_level] || c.risk_level || '中风险';
        const num = c.clause_number ? escapeHtml(c.clause_number) + ' ' : '';
        return `
          <div class="ai-reason-clause">
            <div class="ai-reason-clause-head">
              <span class="ai-reason-level ai-reason-${escapeHtml(c.risk_level || 'mid')}">${escapeHtml(lvl)}</span>
              <span class="ai-reason-title">${num}${escapeHtml(c.title || c.category || '风险条款')}</span>
            </div>
            ${c.explanation ? `<p class="ai-reason-text">${escapeHtml(c.explanation)}</p>` : ''}
            ${c.legal_basis ? `<p class="ai-reason-law"><i data-lucide="scale" style="width:12px;height:12px;"></i>${window.LawRef ? window.LawRef.wrap(escapeHtml(c.legal_basis)) : escapeHtml(c.legal_basis)}</p>` : ''}
          </div>`;
      }).join('');
      // 结论区：仅在确实有风险结论字段时展示（OCR/抽取/检索等步骤没有这些字段）
      const hasConclusion = obj.contract_type || obj.overall_risk || obj.risk_score != null;
      const conclusionHtml = hasConclusion ? `
          <div class="ai-reasoning-conclusion">
            ${obj.contract_type ? `<span class="ai-reason-item">合同类型：<b>${escapeHtml(obj.contract_type)}</b></span>` : ''}
            ${obj.overall_risk ? `<span class="ai-reason-item">总体风险：<b style="color:${riskColor}">${escapeHtml(obj.overall_risk)}</b></span>` : ''}
            ${obj.risk_score != null ? `<span class="ai-reason-item">风险评分：<b style="color:${riskColor}">${obj.risk_score} 分</b></span>` : ''}
          </div>` : '';
      // 原始数据（JSON）：剔除 ai_reasoning（即上方思考过程文字），其余完整保留，增强可靠性
      const rawData = {};
      Object.keys(obj || {}).forEach((k) => { if (k !== 'ai_reasoning') rawData[k] = obj[k]; });
      const rawJsonHtml = `
          <details class="ai-reason-raw">
            <summary><i data-lucide="braces"></i>原始数据（JSON）· 供核对思考过程依据</summary>
            <pre>${escapeHtml(JSON.stringify(rawData, null, 2))}</pre>
          </details>`;
      return `
        <div class="ai-reasoning">
          <div class="ai-reasoning-head">
            <i data-lucide="brain"></i>
            <span>AI 思考过程</span>
            <em>以下为模型在本步骤的真实推理过程</em>
          </div>
          <p class="ai-reasoning-body">${escapeHtml(obj.ai_reasoning)}</p>
          ${conclusionHtml}
          ${clausesHtml ? `<div class="ai-reasoning-sub">识别到的风险条款（${clauses.length}）</div>${clausesHtml}` : ''}
          ${rawJsonHtml}
        </div>`;
    },

    updateToolCard(stepId, status, extra) {
      const card = this.toolCards[stepId];
      if (!card) return;
      card.dataset.status = status;
      const statusEl = card.querySelector('.tool-status');
      if (statusEl) {
        const map = {
          running: '执行中…',
          success: '成功',
          failed: '失败',
          skipped: '已跳过',
        };
        statusEl.textContent = map[status] || status;
      }
      if (extra) {
        if (extra.summary) {
          const s = card.querySelector('.tool-summary');
          if (s) s.textContent = extra.summary;
        }
        if (extra.duration_ms != null) {
          let meta = card.querySelector('.tool-meta');
          if (!meta) {
            meta = document.createElement('div');
            meta.className = 'tool-meta';
            card.appendChild(meta);
          }
          meta.textContent = `耗时 ${extra.duration_ms}ms`;
        }
        if (extra.error) {
          let err = card.querySelector('.tool-error');
          if (!err) {
            err = document.createElement('div');
            err.className = 'tool-error';
            card.appendChild(err);
          }
          err.textContent = extra.error;
        }
      }
      // 失败/跳过时显示操作按钮
      const actions = card.querySelector('.tool-actions');
      if (actions) {
        if (status === 'failed' || status === 'skipped') {
          actions.style.display = 'flex';
        } else if (status === 'success') {
          // 成功后只保留"查看原始输出"按钮
          actions.style.display = 'flex';
          const retry = actions.querySelector('[data-tool-act="retry"]');
          const skip = actions.querySelector('[data-tool-act="skip"]');
          if (retry) retry.style.display = 'none';
          if (skip) skip.style.display = 'none';
        }
      }
      if (window.LucideIcon) LucideIcon.refresh(card);
    },

    appendApprovalCard(evt) {
      const html = `
        <div class="tl-approval-card" data-approval-id="${escapeHtml(evt.approval_id)}" data-decision="pending">
          <div class="approval-head">
            <div class="approval-icon"><i data-lucide="shield-question"></i></div>
            <div>
              <div class="approval-title">${escapeHtml(evt.title || '高风险操作需审批')}</div>
              <div class="approval-scope">scope: ${escapeHtml(evt.scope || '')} · step: ${escapeHtml(evt.step_id || '')}</div>
            </div>
          </div>
          <div class="approval-actions">
            <button class="ac-btn ac-btn-primary" data-approval-act="approved" data-approval-id="${escapeHtml(evt.approval_id)}"><i data-lucide="check"></i>批准</button>
            <button class="ac-btn" data-approval-act="modify" data-approval-id="${escapeHtml(evt.approval_id)}"><i data-lucide="edit"></i>修改后批准</button>
            <button class="ac-btn" data-approval-act="rejected" data-approval-id="${escapeHtml(evt.approval_id)}"><i data-lucide="x"></i>拒绝</button>
          </div>
          <div class="approval-modify" style="display:none;">
            <textarea class="approval-modify-input" placeholder="暂未实现参数编辑，点击下方确认即视为批准…"></textarea>
            <button class="ac-btn ac-btn-sm ac-btn-primary" data-approval-act="approved" data-approval-id="${escapeHtml(evt.approval_id)}"><i data-lucide="check"></i>确认修改并批准</button>
          </div>
          <div class="approval-decision" style="display:none;"></div>
        </div>`;
      this.appendTimeline(html, true, 'approval');
      const tl = document.getElementById('acTimeline');
      const card = tl.querySelector(`.tl-approval-card[data-approval-id="${CSS.escape(evt.approval_id)}"]`);
      if (card) {
        this.approvalCards[evt.approval_id] = card;
        card.querySelectorAll('[data-approval-act]').forEach((btn) => {
          btn.addEventListener('click', () => {
            const decision = btn.dataset.approvalAct;
            const aid = btn.dataset.approvalId;
            if (decision === 'modify') {
              // 显示修改框
              const modify = card.querySelector('.approval-modify');
              if (modify) modify.style.display = 'block';
              return;
            }
            // 提交后立即禁用所有审批按钮，防止重复提交 + 避免切换 Run 时的 ERR_ABORTED 噪音
            card.querySelectorAll('[data-approval-act]').forEach((b) => {
              b.disabled = true;
              b.style.opacity = '0.5';
            });
            this.appendSystem(`审批提交中：${decision === 'approved' ? '通过' : '拒绝'}…`);
            fetch('/pact-api/agent/runs/' + this.runId + '/approvals/' + aid, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ decision }),
            }).then((r) => { if (!r.ok) throw r; })
              .catch((e) => {
                // AbortError 是用户切换 Run/导航导致的正常中止，不报失败
                if (e.name !== 'AbortError') {
                  this.appendSystem('审批提交失败：' + e.message);
                  // 恢复按钮可点击
                  card.querySelectorAll('[data-approval-act]').forEach((b) => {
                    b.disabled = false;
                    b.style.opacity = '';
                  });
                }
              });
          });
        });
      }
    },

    updateApprovalCard(approvalId, decision) {
      const card = this.approvalCards[approvalId];
      if (!card) return;
      card.dataset.decision = decision;
      const actions = card.querySelector('.approval-actions');
      if (actions) actions.style.display = 'none';
      const modify = card.querySelector('.approval-modify');
      if (modify) modify.style.display = 'none';
      const dec = card.querySelector('.approval-decision');
      if (dec) {
        dec.style.display = 'block';
        dec.textContent = decision === 'approved' ? '已批准' : '已拒绝';
      }
      if (window.LucideIcon) LucideIcon.refresh(card);
    },

    appendArtifactCard(artifact, scroll = true) {
      const a = artifact || {};
      const meta = a.data || {};
      const metaStr = Object.entries(meta)
        .map(([k, v]) => `${k}: ${v}`)
        .join(' · ');
      const fileId = a.file_id || this.state.file_id || '';
      const viewLink = fileId
        ? `<a class="ac-btn" href="result.html?file_id=${encodeURIComponent(fileId)}" target="_blank"><i data-lucide="external-link"></i>查看风险详情</a>
           <a class="ac-btn" href="report.html?file_id=${encodeURIComponent(fileId)}" target="_blank"><i data-lucide="file-text"></i>合同审查报告</a>`
        : '<span class="inspector-empty">无关联文件</span>';
      const html = `
        <div class="tl-artifact-card">
          <div class="artifact-icon"><i data-lucide="file-text"></i></div>
          <div class="artifact-main">
            <div class="artifact-title">${escapeHtml(a.title || '审查产物')}</div>
            <div class="artifact-meta">${escapeHtml(metaStr)}</div>
          </div>
          <div class="tool-actions">${viewLink}</div>
        </div>`;
      this.appendTimeline(html, scroll, 'artifact');
      this.refreshInspectorArtifacts();
    },

    // ============ 检查器 ============
    refreshInspectorAll() {
      if (!this.runId) return;
      fetch('/pact-api/agent/runs/' + this.runId)
        .then((r) => r.json())
        .then((data) => {
          this.state = Object.assign({}, this.state, data);
          this.renderInspector();
          this.renderMemory(this.currentMemKind);
          // 同步刷新审计日志（保留当前筛选）
          const sel = document.getElementById('acAuditFilter');
          this.renderAudit(sel ? sel.value : '');
        })
        .catch(() => {});
    },

    refreshInspectorArtifacts() {
      if (!this.runId) return;
      fetch('/pact-api/agent/runs/' + this.runId)
        .then((r) => r.json())
        .then((data) => {
          this.state.artifacts = data.artifacts || [];
          this.state.cited_laws = data.cited_laws || [];
          this.state.tool_stats = data.tool_stats || {};
          this.state.cost = data.cost || this.state.cost;
          this.renderInspector();
        })
        .catch(() => {});
    },

    renderInspector() {
      // 成本统计
      const costEl = document.getElementById('acCost');
      if (costEl) {
        const c = this.state.cost || {};
        const keys = ['total_tokens', 'prompt_tokens', 'completion_tokens', 'llm_calls', 'tool_calls', 'tool_succeeded', 'tool_failed', 'tool_retries', 'errors'];
        const any = keys.some((k) => c[k]);
        if (!any) {
          costEl.innerHTML = '<div class="inspector-empty">暂无</div>';
        } else {
          costEl.innerHTML = `
            <div class="inspector-row"><span class="label">Tokens</span><span class="value">${(c.total_tokens || 0).toLocaleString()}</span></div>
            <div class="inspector-row"><span class="label">LLM 调用</span><span class="value">${c.llm_calls || 0}</span></div>
            <div class="inspector-row"><span class="label">工具调用</span><span class="value">${c.tool_calls || 0}</span></div>
            <div class="inspector-row"><span class="label">成功/失败</span><span class="value">${c.tool_succeeded || 0}/${c.tool_failed || 0}</span></div>
            <div class="inspector-row"><span class="label">重试/错误</span><span class="value">${c.tool_retries || 0}/${c.errors || 0}</span></div>
            <div class="inspector-row"><span class="label">总耗时</span><span class="value">${formatElapsed(this.state.elapsed_ms)}</span></div>
          `;
        }
      }
      // 引用法条
      const laws = document.getElementById('acLaws');
      if (laws) {
        const items = this.state.cited_laws || [];
        if (!items.length) {
          laws.innerHTML = '<div class="inspector-empty">暂无</div>';
        } else {
          laws.innerHTML = items.map((t) => `<div class="law-item">${escapeHtml(t)}</div>`).join('');
        }
      }
      // 工具统计
      const ts = document.getElementById('acToolStats');
      if (ts) {
        const stats = this.state.tool_stats || {};
        const keys = Object.keys(stats);
        if (!keys.length) {
          ts.innerHTML = '<div class="inspector-empty">暂无</div>';
        } else {
          ts.innerHTML = keys.map((k) => {
            const s = stats[k];
            const dur = s.finished && s.started ? (s.finished - s.started) + 'ms' : '—';
            return `<div class="inspector-row"><span class="label">${escapeHtml(k)}</span><span class="value">${escapeHtml(dur)}</span></div>`;
          }).join('');
        }
      }
      // 产物
      const arts = document.getElementById('acArtifacts');
      if (arts) {
        const list = this.state.artifacts || [];
        if (!list.length) {
          arts.innerHTML = '<div class="inspector-empty">暂无</div>';
        } else {
          arts.innerHTML = list.map((a) => {
            const meta = a.data ? Object.entries(a.data).map(([k, v]) => `${k}: ${v}`).join(' · ') : '';
            return `<div class="inspector-row"><span class="label">${escapeHtml(a.title)}</span><span class="value">${escapeHtml(meta)}</span></div>`;
          }).join('');
        }
      }
    },

    // ============ 记忆区 ============
    currentMemKind: 'run_context',

    renderMemory(kind) {
      if (kind) this.currentMemKind = kind;
      else kind = this.currentMemKind;
      const wrap = document.getElementById('acMemory');
      if (!wrap || !this.runId) return;
      wrap.innerHTML = '<div class="inspector-empty">加载中…</div>';
      fetch(`/pact-api/agent/runs/${encodeURIComponent(this.runId)}/memory?kind=${encodeURIComponent(kind)}`)
        .then((r) => r.json())
        .then((data) => {
          const items = data.items || [];
          if (!items.length) {
            wrap.innerHTML = '<div class="inspector-empty">暂无</div>';
            return;
          }
          wrap.innerHTML = items.map((m) => `
            <div class="memory-item" data-mem-id="${m.id}">
              <div class="memory-content">${escapeHtml(m.content)}</div>
              <div class="memory-meta">
                <span class="memory-source">${escapeHtml(m.source || '—')}</span>
                <button class="ac-btn ac-btn-sm mem-del" data-mem-id="${m.id}"><i data-lucide="trash-2"></i></button>
              </div>
            </div>
          `).join('');
          wrap.querySelectorAll('.mem-del').forEach((btn) => {
            btn.addEventListener('click', () => {
              const mid = btn.dataset.memId;
              fetch(`/pact-api/agent/runs/${encodeURIComponent(this.runId)}/memory/${encodeURIComponent(mid)}`, { method: 'DELETE' })
                .then((r) => { if (!r.ok) throw r; })
                .then(() => this.renderMemory(kind))
                .catch((e) => this.appendSystem('删除记忆失败：' + e.message));
            });
          });
          if (window.LucideIcon) LucideIcon.refresh(wrap);
        })
        .catch((e) => {
          wrap.innerHTML = `<div class="inspector-empty">加载失败：${escapeHtml(e.message)}</div>`;
        });
    },
  };

  // 暴露到全局
  window.AgentConsole = AgentConsole;

  // 自动初始化
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => AgentConsole.init());
  } else {
    AgentConsole.init();
  }
})();

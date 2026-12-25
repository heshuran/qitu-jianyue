/* 启途鉴约 · 通用侧边栏组件 v5
 * 全列布局：侧边栏占满左侧高度（sticky + calc(100vh - nav)）
 * 高亮规则：同一时刻只有一项灰底高亮（sb-active）；点击谁谁高亮，未点击项保持原样
 * 锚点项（#xxx）：点击平滑滚动到对应栏目并高亮
 * 历史合同列表：config.historyList=true 时，顶部渲染已审查合同列表（仅登录用户可见）
 */
(function () {
  const STORAGE_KEY = 'qitujianyue_sidebar';
  const TOKEN_KEY = 'qitujianyue_token';
  const NAV_HEIGHT = 57;

  // Lucide 图标名映射
  const ICONS = {
    home: 'house', upload: 'upload', history: 'history', compare: 'arrow-left-right',
    shield: 'shield-check', alert: 'triangle-alert', doc: 'file-text',
    user: 'user', report: 'file-bar-chart', gear: 'settings', lock: 'lock',
    bell: 'bell', chart: 'bar-chart-3', list: 'list', book: 'book-open',
    scale: 'scale', info: 'info', star: 'star', search: 'search',
    eye: 'eye', logout: 'log-out', plus: 'plus', sparkles: 'sparkles',
    edit: 'pencil', download: 'download', msg: 'message-circle',
  };

  // 内置 SVG 图标（24×24 线性风格，currentColor 继承文字色）
  // 不依赖外部图标库 CDN，保证任何网络环境下都能稳定渲染
  const SVG_ICONS = {
    upload: '<path d="M12 17V3"/><path d="m6 9 6-6 6 6"/><path d="M19 21H5"/>',
    shield: '<path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/>',
    doc: '<path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z"/><path d="M14 3v5h5"/><path d="M9 13h6"/><path d="M9 17h4"/>',
    compare: '<path d="M8 3 4 7l4 4"/><path d="M4 7h16"/><path d="m16 21 4-4-4-4"/><path d="M20 17H4"/>',
    alert: '<path d="M12 4 2.5 20h19z"/><path d="M12 10v4"/><path d="M12 17h.01"/>',
    msg: '<path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5c-1.5 0-3-.4-4.2-1.1L3 21l2.1-5.3A8.5 8.5 0 1 1 21 11.5z"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 8h.01"/>',
    edit: '<path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5z"/>',
    list: '<path d="M8 6h13"/><path d="M8 12h13"/><path d="M8 18h13"/><path d="M3 6h.01"/><path d="M3 12h.01"/><path d="M3 18h.01"/>',
    book: '<path d="M2 4h6a4 4 0 0 1 4 4v12a3 3 0 0 0-3-3H2z"/><path d="M22 4h-6a4 4 0 0 0-4 4v12a3 3 0 0 1 3-3h7z"/>',
    scale: '<path d="M12 3v18"/><path d="M5 7h14"/><path d="m5 7-3 6a3.5 3.5 0 0 0 6 0z"/><path d="m19 7 3 6a3.5 3.5 0 0 1-6 0z"/><path d="M8 21h8"/>',
    chart: '<path d="M3 3v18h18"/><path d="M8 17v-6"/><path d="M13 17V7"/><path d="M18 17v-9"/>',
    sparkles: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z"/>',
    history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 3"/>',
  };
  const SVG_SHELL = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width:18px;height:18px;flex-shrink:0;">BODY</svg>';

  function getIcon(name, size) {
    const body = SVG_ICONS[name] || SVG_ICONS.doc;
    const s = size || 18;
    return SVG_SHELL.replace('BODY', body).replace('width:18px;height:18px', 'width:' + s + 'px;height:' + s + 'px');
  }

  function isHidden() {
    return localStorage.getItem(STORAGE_KEY) === 'hidden';
  }

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function riskBadge(risk) {
    if (!risk) return '';
    const m = {
      '低': 'bg-green-100 text-green-700',
      '中': 'bg-yellow-100 text-yellow-700',
      '高': 'bg-red-100 text-red-700',
    };
    const cls = m[risk] || 'bg-gray-100 text-gray-600';
    return `<span class="px-1.5 py-0.5 text-[10px] rounded ${cls}">${escapeHtml(risk)}</span>`;
  }

  // 拉取历史合同列表（已审查）
  async function fetchHistoryContracts() {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) return [];
    try {
      const res = await fetch('/pact-api/user/history', {
        headers: { 'Authorization': 'Bearer ' + token },
      });
      if (!res.ok) return [];
      const data = await res.json();
      return (data.items || []).slice(0, 30);
    } catch (e) {
      return [];
    }
  }

  // 渲染历史合同列表 HTML（展开态）
  function buildHistoryListHTML(items, currentPage) {
    if (!items.length) {
      return `<div class="px-3 py-2 text-xs text-gray-400">暂无历史合同</div>`;
    }
    return items.map(it => {
      // 点击跳转：在功能中心页面 → 跳到当前页带 ?file_id=xxx
      // 在工作台相关页 → 跳 result.html?file_id=xxx
      const target = currentPage === 'result.html' || currentPage === 'report.html' || currentPage === 'compare.html' || currentPage === 'upload.html'
        ? `${currentPage}?file_id=${encodeURIComponent(it.file_id)}`
        : `result.html?file_id=${encodeURIComponent(it.file_id)}`;
      const risk = riskBadge(it.overall_risk);
      const score = it.risk_score != null
        ? `<span class="text-[10px] text-gray-400">评分 ${it.risk_score}</span>`
        : '';
      const name = escapeHtml(it.filename || '').slice(0, 22);
      const time = escapeHtml((it.created_at || '').slice(0, 10));
      return `<a href="${target}" class="sb-hi block px-2.5 py-2 rounded-lg text-xs text-gray-600 hover:bg-primary/5 hover:text-primary transition cursor-pointer" title="${escapeHtml(it.filename || '')}">
        <div class="flex items-center justify-between gap-1 mb-0.5">
          <span class="truncate font-medium">${name}</span>
          ${risk}
        </div>
        <div class="flex items-center justify-between text-[10px] text-gray-400">
          <span>${time}</span>
          ${score}
        </div>
      </a>`;
    }).join('');
  }

  // 收起态历史合同列表（仅图标）
  function buildHistoryCollapsedHTML(items) {
    if (!items.length) return '';
    return items.slice(0, 8).map(it => {
      return `<a href="result.html?file_id=${encodeURIComponent(it.file_id)}" class="sb-hi-c block py-2 px-1 rounded text-gray-400 hover:text-primary hover:bg-primary/5 transition cursor-pointer text-center" title="${escapeHtml(it.filename || '')}">
        ${getIcon('doc', 'w-4 h-4 inline-block')}
      </a>`;
    }).join('');
  }

  function inject() {
    const config = window.__SIDEBAR_CONFIG__;
    if (!config || !config.items || !config.items.length) return;

    // 统一高亮样式：选中项灰底深字，未选中保持原样
    if (!document.getElementById('sbStyle')) {
      const st = document.createElement('style');
      st.id = 'sbStyle';
      st.textContent = `
        .sb-item.sb-active { background: #E8EDF3 !important; color: #0A192F !important; font-weight: 500; }
        .sb-item.sb-active span:first-child, .sb-item.sb-active svg { color: #0A192F !important; }
        /* 收起态：图标下方的小字备注 */
        .sb-mini-label {
          font-size: 11px; line-height: 1.2; color: inherit;
          max-width: 64px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
        }
        /* 层级菜单：展开的父项加粗，小分支缩进+竖线归属 */
        .sb-parent { font-weight: 600; color: #0A192F !important; }
        .sb-sub {
          margin: 2px 0 6px 21px; padding-left: 7px;
          border-left: 2px solid #E2E8F0;
          display: flex; flex-direction: column; gap: 2px;
        }
        .sb-sub-item { font-size: 13px; padding: 6px 8px; }
        .sb-sub .sb-sub { margin: 2px 0 2px 12px; }
      `;
      document.head.appendChild(st);
    }

    // 设置唯一高亮：清除所有 sb-item 的 sb-active，仅目标项添加
    let lastActiveHref = null;
    function setActiveItem(target) {
      document.querySelectorAll('.sb-item').forEach(el => el.classList.remove('sb-active'));
      if (target) {
        target.classList.add('sb-active');
        lastActiveHref = target.getAttribute('href') || null;
      }
    }
    // 收起/展开重渲染后，恢复之前的高亮项
    function restoreActive() {
      if (!lastActiveHref) return;
      const link = document.querySelector(`.sb-item[href="${lastActiveHref}"]`);
      if (link) {
        document.querySelectorAll('.sb-item').forEach(el => el.classList.remove('sb-active'));
        link.classList.add('sb-active');
      }
    }

    const hidden = isHidden() || (config.collapsedByDefault && localStorage.getItem(STORAGE_KEY) !== 'visible');
    const EXPANDED_W = '240px';
    const COLLAPSED_W = '72px';
    const currentPage = location.pathname.split('/').pop() || 'index.html';
    const showHistory = !!config.historyList;

    // 构建菜单项（递归支持多级：item.open=true 时展开 children 小分支，缩进+竖线归属父项）
    // 收起态：竖排「图标 + 下方小字备注」，让人看懂每个按钮的用途
    function renderItem(item, isCollapsed, level) {
      const active = item.active ? 'sb-active' : '';
      const title = `title="${item.label}"`;
      if (isCollapsed) {
        const shortLabel = item.short || item.label;
        return `<a href="${item.href || '#'}" ${title} class="sb-item flex flex-col items-center justify-center gap-1 px-1 py-2 rounded-lg transition cursor-pointer text-gray-500 hover:bg-gray-50 hover:text-primary ${active}" ${item.onclick ? `onclick="${item.onclick}"` : ''}>
          <span class="text-gray-400 flex-shrink-0">${getIcon(item.icon)}</span>
          <span class="sb-mini-label">${shortLabel}</span>
        </a>`;
      }
      const label = `<span>${item.label}</span>`;
      const badge = (level === 0 && item.badge) ? `<span class="ml-auto text-[10px] px-1.5 py-0.5 bg-primary/10 text-primary rounded-full whitespace-nowrap">${item.badge}</span>` : '';
      // 展开的父项：加粗深色标识当前位置
      const parentCls = item.open ? 'sb-parent' : '';
      const rowCls = level === 0 ? 'px-3 py-2.5 text-sm space-x-2.5 rounded-lg' : 'sb-sub-item';
      let html = `<a href="${item.href || '#'}" ${title} class="sb-item ${parentCls} flex items-center ${rowCls} transition cursor-pointer text-gray-600 hover:bg-gray-50 hover:text-primary ${active}" ${item.onclick ? `onclick="${item.onclick}"` : ''}>
        <span class="text-gray-400 flex-shrink-0">${getIcon(item.icon, level === 0 ? 18 : 14)}</span>
        ${label}
        ${badge}
      </a>`;
      // 小分支：归属父项，缩进 + 左侧竖线（支持二级嵌套）
      if (item.open && Array.isArray(item.children) && item.children.length) {
        html += `<div class="sb-sub">` + item.children.map(ch => renderItem(ch, isCollapsed, level + 1)).join('') + `</div>`;
      }
      return html;
    }

    function buildItems(items, isCollapsed) {
      return items.map(item => renderItem(item, isCollapsed, 0)).join('');
    }

    function buildGroups(groups, isCollapsed) {
      if (!groups) return '';
      return groups.map(g => {
        const header = isCollapsed ? '' : `<div class="px-3 py-1.5 text-xs font-semibold text-gray-400 uppercase tracking-wide">${g.title}</div>`;
        return header + buildItems(g.items, isCollapsed);
      }).join('');
    }

    // 历史合同区占位（异步填充）
    const historyPlaceholderExpanded = showHistory
      ? `<div id="sbHistoryWrap" class="border-b border-gray-100">
          <div class="px-3 py-1.5 text-xs font-semibold text-gray-500 uppercase tracking-wide flex items-center justify-between">
            <span>历史合同</span>
            ${getIcon('doc')}
          </div>
          <div id="sbHistoryList" class="px-1.5 pb-2 space-y-0.5 max-h-[40vh] overflow-y-auto">
            <div class="px-2 py-2 text-xs text-gray-400">加载中...</div>
          </div>
        </div>`
      : '';

    const historyPlaceholderCollapsed = showHistory
      ? `<div id="sbHistoryCollapsedWrap" class="border-b border-gray-100 py-1">
          <div id="sbHistoryCollapsedList" class="space-y-0.5">
            <div class="py-2 text-center text-gray-300 text-[10px]">···</div>
          </div>
        </div>`
      : '';

    // 展开状态 HTML —— 全列布局（sticky 撑满高度）
    const expandedHtml = `
      <div id="sbExpanded" class="bg-white border-r border-gray-100 flex flex-col" style="width:${EXPANDED_W};height:calc(100vh - ${NAV_HEIGHT}px);position:sticky;top:${NAV_HEIGHT}px;align-self:flex-start;transition:width .3s ease;">
        <div class="px-4 py-3 border-b border-gray-100 flex items-center justify-between flex-shrink-0">
          <div class="min-w-0">
            <h3 class="text-sm font-semibold text-gray-800 truncate">${config.title || '导航'}</h3>
            ${config.subtitle ? `<p class="text-xs text-gray-400 mt-0.5 truncate">${config.subtitle}</p>` : ''}
          </div>
          <button id="sbCollapse" class="flex-shrink-0 w-7 h-7 rounded-md bg-primary/10 text-primary hover:bg-primary hover:text-white transition flex items-center justify-center font-bold" title="收起侧边栏" style="font-size:15px;letter-spacing:-0.5px;">&lt;&lt;</button>
        </div>
        ${historyPlaceholderExpanded}
        <nav class="flex-1 overflow-y-auto py-2 space-y-0.5 px-2">
          ${buildItems(config.items, false)}
          ${buildGroups(config.groups, false)}
        </nav>
      </div>`;

    // 收起状态 HTML（窄条：图标 + 下方小字备注）—— 全列布局
    const collapsedHtml = `
      <div id="sbCollapsed" class="bg-white border-r border-gray-100 flex flex-col" style="width:${COLLAPSED_W};height:calc(100vh - ${NAV_HEIGHT}px);position:sticky;top:${NAV_HEIGHT}px;align-self:flex-start;transition:width .3s ease;">
        <div class="py-3 border-b border-gray-100 flex flex-col items-center gap-1 flex-shrink-0">
          <button id="sbExpand" class="w-7 h-7 rounded-md bg-primary/10 text-primary hover:bg-primary hover:text-white transition flex items-center justify-center font-bold" title="展开侧边栏" style="font-size:15px;letter-spacing:-0.5px;">&gt;&gt;</button>
          <span class="sb-mini-label" style="color:#94A3B8;white-space:normal;overflow:visible;max-width:none;text-align:center;line-height:1.3;">展开查看具体功能</span>
        </div>
        ${historyPlaceholderCollapsed}
        <nav class="flex-1 overflow-y-auto py-2 space-y-1 px-1">
          ${buildItems(config.items, true)}
          ${buildGroups(config.groups, true)}
        </nav>
      </div>`;

    // 创建外层 flex 容器，包裹侧边栏 + 主内容
    const mainContent = document.querySelector('.main-content') || document.querySelector('main') || document.querySelector('.max-w-7xl, .max-w-6xl, .max-w-4xl, .max-w-3xl');
    if (!mainContent) return;

    // 记住原始 class，方便恢复
    mainContent.dataset.sbOrigClass = mainContent.className;

    // 创建 wrapper
    const wrapper = document.createElement('div');
    wrapper.id = 'sbWrapper';
    wrapper.style.cssText = 'display:flex;min-height:calc(100vh - ' + NAV_HEIGHT + 'px);max-width:100%;';

    // 将主内容移入 wrapper，并覆盖样式使其填满剩余空间
    mainContent.parentNode.insertBefore(wrapper, mainContent);
    wrapper.appendChild(mainContent);
    mainContent.style.cssText += 'flex:1 1 0;min-width:0;max-width:none !important;margin-left:0 !important;margin-right:0 !important;';

    // 插入侧边栏
    wrapper.insertAdjacentHTML('afterbegin', hidden ? collapsedHtml : expandedHtml);

    // 异步填充历史合同列表
    if (showHistory) {
      fetchHistoryContracts().then(items => {
        // 展开态
        const listEl = document.getElementById('sbHistoryList');
        if (listEl) listEl.innerHTML = buildHistoryListHTML(items, currentPage);
        // 收起态
        const colListEl = document.getElementById('sbHistoryCollapsedList');
        if (colListEl) colListEl.innerHTML = buildHistoryCollapsedHTML(items);
        if (window.LucideIcon) LucideIcon.refresh();
      });
    }

    // 切换函数
    function showExpanded() {
      const old = document.getElementById('sbCollapsed');
      if (old) old.outerHTML = expandedHtml;
      bindExpanded();
      restoreActive();
      localStorage.setItem(STORAGE_KEY, 'visible');
      // 重新拉取历史列表
      if (showHistory) {
        fetchHistoryContracts().then(items => {
          const listEl = document.getElementById('sbHistoryList');
          if (listEl) listEl.innerHTML = buildHistoryListHTML(items, currentPage);
          if (window.LucideIcon) LucideIcon.refresh();
        });
      }
    }
    function showCollapsed() {
      const old = document.getElementById('sbExpanded');
      if (old) old.outerHTML = collapsedHtml;
      bindCollapsed();
      restoreActive();
      localStorage.setItem(STORAGE_KEY, 'hidden');
      if (showHistory) {
        fetchHistoryContracts().then(items => {
          const colListEl = document.getElementById('sbHistoryCollapsedList');
          if (colListEl) colListEl.innerHTML = buildHistoryCollapsedHTML(items);
          if (window.LucideIcon) LucideIcon.refresh();
        });
      }
    }
    function bindExpanded() {
      const btn = document.getElementById('sbCollapse');
      if (btn) btn.addEventListener('click', showCollapsed);
    }
    function bindCollapsed() {
      const btn = document.getElementById('sbExpand');
      if (btn) btn.addEventListener('click', showExpanded);
    }
    bindExpanded();
    bindCollapsed();

    // 移动端：默认收起
    if (window.innerWidth < 768 && !hidden) {
      showCollapsed();
    }

    // 渲染 Lucide 图标
    if (window.LucideIcon) {
      LucideIcon.refresh();
    }

    // 拦截侧栏点击：
    // 1) 锚点项（#xxx）→ 平滑滚动到对应栏目并高亮当前项
    // 2) 同页面导航 → pushState + 回调更新内容（侧边栏保持不动）并高亮
    // 3) 跨页导航 → 原生跳转，高亮由新页面配置决定
    const currentFile = location.pathname.split('/').pop() || 'index.html';
    document.querySelectorAll('.sb-item[href]').forEach(link => {
      link.addEventListener('click', (e) => {
        const href = link.getAttribute('href') || '';
        if (!href || href.startsWith('http')) return;

        // 锚点项：平滑滚动 + 唯一高亮
        if (href.startsWith('#')) {
          const targetEl = document.getElementById(href.slice(1));
          if (targetEl) {
            e.preventDefault();
            setActiveItem(link);
            lastActiveHref = href;
            targetEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
          }
          return; // 锚点无效时放行默认行为
        }

        try {
          const url = new URL(href, location.href);
          const targetFile = url.pathname.split('/').pop() || 'index.html';
          // 仅拦截同页面导航
          if (targetFile !== currentFile) return;
          e.preventDefault();
          // 更新 URL（不刷新页面）
          const newUrl = url.href;
          history.pushState({}, '', newUrl);
          // 更新侧边栏 active 状态
          updateSidebarActiveState(config, url);
          lastActiveHref = href;
          // 调用页面级导航回调（如果定义了）
          if (typeof window.__SIDEBAR_NAV__ === 'function') {
            window.__SIDEBAR_NAV__(url);
          }
          // 滚动到顶部
          window.scrollTo({ top: 0, behavior: 'smooth' });
        } catch (err) {
          // URL 解析失败，放行原生导航
        }
      });
    });

    // 监听浏览器前进/后退按钮
    window.addEventListener('popstate', () => {
      const url = new URL(location.href);
      const targetFile = url.pathname.split('/').pop() || 'index.html';
      if (targetFile === currentFile) {
        updateSidebarActiveState(config, url);
        if (typeof window.__SIDEBAR_NAV__ === 'function') {
          window.__SIDEBAR_NAV__(url);
        }
      }
    });
  }

  // 更新侧边栏菜单项的 active 高亮状态（同页面带参数导航，如法律库分类切换）
  // 规则：同一时刻仅一项灰底高亮（sb-active）
  function updateSidebarActiveState(config, url) {
    const cat = url.searchParams.get('cat') || 'all';
    const aliasMap = { risk: '劳动合同法', case: '最高人民法院劳动争议司法解释', term: '民法典', '司法解释': '最高人民法院劳动争议司法解释' };
    const activeCat = aliasMap[cat] || cat;
    let matched = null;
    document.querySelectorAll('.sb-item').forEach(el => {
      const href = el.getAttribute('href') || '';
      // 从 href 解析 cat 参数
      let itemCat = 'all';
      try {
        const itemUrl = new URL(href, location.href);
        const c = itemUrl.searchParams.get('cat');
        itemCat = c ? (aliasMap[c] || c) : 'all';
      } catch (e) { /* ignore */ }
      if (href && itemCat === activeCat && !matched && !href.startsWith('#')) {
        matched = el;
      }
    });
    document.querySelectorAll('.sb-item').forEach(el => el.classList.remove('sb-active'));
    if (matched) matched.classList.add('sb-active');
  }

  // 即时注入（移除 150ms 延迟，避免侧边栏闪烁）
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', inject);
  } else {
    inject();
  }
})();

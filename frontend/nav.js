/* 启途鉴约 · 全局导航栏组件 v3
 * 菜单：首页 | 工作台▾ | 功能中心▾ | 法律知识库▾
 * 右上角：主题切换 + 头像下拉（个人资料/我的报告/偏好设置/退出登录）
 * 样式：蓝紫渐变科技感，固定顶部+流光线条
 * 交互：PC 悬浮展开，移动端点击展开，淡入+下移 0.2s
 */
(function () {
  const TOKEN_KEY = 'qitujianyue_token';
  const USER_KEY = 'qitujianyue_username';

  const MENUS = [
    { label: '首页', href: 'index.html', key: 'index' },
    {
      label: '工作台', key: 'workbench',
      children: [
        { label: '工作台首页', href: 'workbench.html', icon: 'chart' },
        { label: 'Run 控制台', href: 'run-console.html', icon: 'sparkles' },
      ]
    },
    {
      label: '功能中心', key: 'features',
      children: [
        { label: '快速合同审查', href: 'upload.html', icon: 'upload' },
        { label: '风险详情', href: 'result.html', icon: 'shield' },
        { label: '导出报告', href: 'report.html', icon: 'doc' },
        { label: '多合同对比', href: 'compare.html', icon: 'compare' },
      ]
    },
    {
      label: '法律知识库', key: 'library',
      children: [
        { label: '知识库首页', href: 'law-library.html', icon: 'book' },
        { label: '民法典', href: 'law-library.html?cat=民法典', icon: 'info' },
        { label: '劳动法', href: 'law-library.html?cat=劳动法', icon: 'scale' },
        { label: '劳动合同法', href: 'law-library.html?cat=劳动合同法', icon: 'scale' },
        { label: '社会保险法', href: 'law-library.html?cat=社会保险法', icon: 'shield' },
        { label: '劳动争议调解仲裁法', href: 'law-library.html?cat=劳动争议调解仲裁法', icon: 'scale' },
        { label: '劳动合同法实施条例', href: 'law-library.html?cat=劳动合同法实施条例', icon: 'doc' },
        { label: '职工带薪年休假条例', href: 'law-library.html?cat=职工带薪年休假条例', icon: 'doc' },
        { label: '工资支付暂行规定', href: 'law-library.html?cat=工资支付暂行规定', icon: 'doc' },
        { label: '女职工劳动保护特别规定', href: 'law-library.html?cat=女职工劳动保护特别规定', icon: 'shield' },
        { label: '最高人民法院劳动争议司法解释', href: 'law-library.html?cat=最高人民法院劳动争议司法解释', icon: 'list' },
      ]
    },
  ];

  // Lucide 图标名映射（通过 icon.js 渲染）
  const ICONS = {
    home: 'house', upload: 'upload', history: 'history', compare: 'arrow-left-right',
    shield: 'shield-check', alert: 'triangle-alert', doc: 'file-text',
    user: 'user', report: 'file-bar-chart', gear: 'settings', lock: 'lock',
    bell: 'bell', chart: 'bar-chart-3', list: 'list', book: 'book-open',
    scale: 'scale', info: 'info', star: 'star', search: 'search',
    logout: 'log-out',
  };

  function iconSvg(name, cls) {
    const lucideName = ICONS[name] || ICONS.home;
    const sizeClass = cls || 'w-4 h-4';
    return `<i data-lucide="${lucideName}" class="${sizeClass}"></i>`;
  }

  function getCurrentPageKey() {
    const p = location.pathname.split('/').pop() || 'index.html';
    if (p === 'index.html') return 'index';
    if (p === 'workbench.html' || p === 'history.html' || p === 'run-console.html') return 'workbench';
    if (p === 'upload.html' || p === 'result.html' || p === 'report.html' || p === 'compare.html') return 'features';
    if (p === 'law-library.html') return 'library';
    if (p === 'profile.html') return 'profile';
    if (p === 'login.html' || p === 'onboarding.html') return '';
    return '';
  }

  function buildNav() {
    const token = localStorage.getItem(TOKEN_KEY);
    const username = localStorage.getItem(USER_KEY);
    const isLoggedIn = !!(token && username);
    const currentKey = getCurrentPageKey();

    let menuHtml = '';
    MENUS.forEach(menu => {
      if (menu.children) {
        const isActive = currentKey === menu.key;
        const childrenHtml = menu.children.map(c => {
          const badge = c.badge ? `<span class="ml-auto text-[10px] px-1.5 py-0.5 bg-primary/10 text-primary rounded-full whitespace-nowrap">${c.badge}</span>` : '';
          return `<a href="${c.href}" class="flex items-center space-x-2.5 px-4 py-2.5 text-sm hover:bg-primary/5 rounded-lg transition group/item">
            <span class="text-gray-400 group-hover/item:text-primary transition">${iconSvg(c.icon)}</span>
            <span class="text-gray-600 group-hover/item:text-primary">${c.label}</span>
            ${badge}
          </a>`;
        }).join('');
        menuHtml += `
          <div class="relative nav-dropdown">
            <button class="flex items-center space-x-1 px-3 py-2 text-sm font-medium rounded-lg transition ${isActive ? 'text-primary' : 'text-gray-600 hover:text-primary'}">
              <span>${menu.label}</span>
              <i data-lucide="chevron-down" class="w-3.5 h-3.5 opacity-50"></i>
            </button>
            <div class="dropdown-menu absolute top-full left-0 mt-1 w-56 bg-white rounded-lg shadow-xl border border-gray-100 p-2 opacity-0 invisible translate-y-1 transition-all duration-200 z-[70]">
              ${childrenHtml}
            </div>
          </div>`;
      } else {
        const isActive = currentKey === menu.key;
        menuHtml += `<a href="${menu.href}" class="px-3 py-2 text-sm font-medium rounded-lg transition ${isActive ? 'text-primary' : 'text-gray-600 hover:text-primary'}">${menu.label}</a>`;
      }
    });

    // 右侧操作区：主题切换 + 头像下拉（个人资料/我的报告/偏好设置/退出登录）
    let rightHtml = '';
    rightHtml += `<button class="theme-toggle" title="切换深色模式"></button>`;
    if (isLoggedIn) {
      rightHtml += `
        <div class="relative nav-dropdown" id="navUserDropdown">
          <button class="flex items-center space-x-2 px-2 py-1.5 rounded-lg hover:bg-primary/5 transition" title="账号">
            <div class="w-7 h-7 rounded-full bg-gradient-to-br from-primary to-secondary flex items-center justify-center text-white text-xs font-medium">${username.charAt(0).toUpperCase()}</div>
            <span class="text-sm text-gray-700 hidden md:inline">${username}</span>
            <i data-lucide="chevron-down" class="w-3.5 h-3.5 opacity-50"></i>
          </button>
          <div class="dropdown-menu absolute top-full right-0 mt-1 w-48 bg-white rounded-lg shadow-xl border border-gray-100 p-2 opacity-0 invisible translate-y-1 transition-all duration-200 z-[70]">
            <a href="profile.html" class="flex items-center space-x-2.5 px-3 py-2 text-sm text-gray-600 hover:text-primary hover:bg-primary/5 rounded-lg transition">
              <span class="text-gray-400">${iconSvg('user')}</span><span>个人资料</span>
            </a>
            <a href="profile.html" class="flex items-center space-x-2.5 px-3 py-2 text-sm text-gray-600 hover:text-primary hover:bg-primary/5 rounded-lg transition">
              <span class="text-gray-400">${iconSvg('report')}</span><span>我的报告</span>
            </a>
            <a href="profile.html" class="flex items-center space-x-2.5 px-3 py-2 text-sm text-gray-600 hover:text-primary hover:bg-primary/5 rounded-lg transition">
              <span class="text-gray-400">${iconSvg('gear')}</span><span>偏好设置</span>
            </a>
            <div class="my-1 border-t border-gray-100"></div>
            <button id="navLogoutBtn" class="flex items-center space-x-2.5 px-3 py-2 text-sm text-gray-500 hover:text-riskHigh rounded-lg transition w-full">
              <span class="text-gray-400">${iconSvg('logout')}</span><span>退出登录</span>
            </button>
          </div>
        </div>`;
    } else {
      rightHtml += `<a href="login.html" class="px-4 py-1.5 text-sm text-white bg-gradient-to-r from-primary to-secondary rounded-lg hover:shadow-lg transition">登录 / 注册</a>`;
    }

    const navHtml = `
      <nav id="globalNav" class="sticky top-0 z-[60] bg-white/90 backdrop-blur-md shadow-sm">
        <!-- 流光线条 -->
        <div style="position:absolute;bottom:0;left:0;right:0;height:2px;background:linear-gradient(90deg,transparent,#667eea,#764ba2,transparent);background-size:200% 100%;animation:navFlow 6s linear infinite;"></div>
        <div class="max-w-7xl mx-auto px-6 py-3 flex items-center justify-between">
          <div class="flex items-center space-x-6">
            <a href="index.html" class="flex items-center space-x-3 flex-shrink-0">
              <img src="logo.png" alt="启途鉴约" class="w-10 h-10 rounded-lg object-contain">
              <span class="hidden sm:inline text-2xl font-black bg-gradient-to-r from-primary to-secondary bg-clip-text text-transparent" style="font-family:'PingFang SC','Microsoft YaHei',sans-serif;letter-spacing:1px;">
                启途鉴约 <span class="text-gray-400 font-light" style="font-size:0.55em;letter-spacing:0.12em;">PACTPATH</span>
              </span>
            </a>
            <div class="hidden md:flex items-center space-x-1">
              ${menuHtml}
            </div>
          </div>
          <div class="flex items-center space-x-3">
            ${rightHtml}
            <button id="navMobileBtn" class="md:hidden p-1.5 rounded-lg hover:bg-gray-100 transition">
              <i data-lucide="menu" class="w-5 h-5 text-gray-600"></i>
            </button>
          </div>
        </div>
        <!-- 移动端菜单 -->
        <div id="navMobileMenu" class="md:hidden hidden border-t border-gray-100 bg-white px-6 py-4 space-y-2 max-h-[70vh] overflow-y-auto">
          ${MENUS.map(m => m.children
            ? `<div class="space-y-1"><p class="text-xs font-semibold text-gray-400 uppercase px-3 py-1">${m.label}</p>${m.children.map(c => `<a href="${c.href}" class="flex items-center space-x-2 px-3 py-2 text-sm text-gray-600 hover:text-primary rounded-lg">${iconSvg(c.icon)}<span>${c.label}</span>${c.badge ? `<span class="text-[10px] px-1.5 py-0.5 bg-primary/10 text-primary rounded-full">${c.badge}</span>` : ''}</a>`).join('')}</div>`
            : `<a href="${m.href}" class="block px-3 py-2 text-sm text-gray-600 hover:text-primary">${m.label}</a>`
          ).join('')}
          ${isLoggedIn ? `<button id="navLogoutBtnMobile" class="flex items-center space-x-2 px-3 py-2 text-sm text-riskRed rounded-lg w-full">${iconSvg('logout')}<span>退出登录</span></button>` : ''}
        </div>
      </nav>
      <style>@keyframes navFlow{0%{background-position:200% 0}100%{background-position:-200% 0}}</style>`;

    return navHtml;
  }

  function inject() {
    const isIndex = (location.pathname.split('/').pop() || 'index.html') === 'index.html';

    // 优先替换占位符，其次插入 body 最前面
    const placeholder = document.getElementById('globalNav');
    if (placeholder) {
      placeholder.outerHTML = buildNav();
    } else {
      // 查找 body 第一个直接子 nav（排除非顶层 nav 如侧边栏）
      const topNav = document.body.querySelector(':scope > nav');
      if (topNav) {
        topNav.outerHTML = buildNav();
      } else {
        document.body.insertAdjacentHTML('afterbegin', buildNav());
      }
    }

    const navEl = document.getElementById('globalNav');

    // index.html 特殊处理：fixed + 滚动变色
    if (isIndex) {
      navEl.classList.remove('sticky');
      navEl.classList.add('fixed', 'top-0', 'left-0', 'right-0');
      navEl.style.background = 'rgba(42,36,86,0.5)';
      navEl.style.backdropFilter = 'blur(16px)';
      navEl.style.borderBottom = '1px solid rgba(255,255,255,0.08)';
      navEl.querySelectorAll('a, span, button').forEach(el => {
        if (!el.classList.contains('text-white') && el.tagName !== 'BUTTON' && !el.closest('.dropdown-menu')) {
          el.style.color = 'rgba(255,255,255,0.8)';
        }
      });
      const hero = document.querySelector('.hero-bg');
      window.addEventListener('scroll', () => {
        const heroBottom = hero ? hero.offsetHeight : 600;
        if (window.scrollY > heroBottom - 80) {
          navEl.style.background = '';
          navEl.style.backdropFilter = '';
          navEl.style.borderBottom = '';
          navEl.classList.add('shadow-sm');
          navEl.querySelectorAll('a, span, button').forEach(el => {
            if (el.style.color === 'rgba(255, 255, 255, 0.8)') el.style.color = '';
          });
        } else {
          navEl.classList.remove('shadow-sm');
          navEl.style.background = 'rgba(42,36,86,0.5)';
          navEl.style.backdropFilter = 'blur(16px)';
          navEl.style.borderBottom = '1px solid rgba(255,255,255,0.08)';
        }
      });
    }

    // 下拉菜单交互（PC 悬浮）
    document.querySelectorAll('.nav-dropdown').forEach(dd => {
      const menu = dd.querySelector('.dropdown-menu');
      dd.addEventListener('mouseenter', () => {
        menu.classList.remove('opacity-0', 'invisible', 'translate-y-1');
      });
      dd.addEventListener('mouseleave', () => {
        menu.classList.add('opacity-0', 'invisible', 'translate-y-1');
      });
    });

    // 拦截导航栏中同页面链接：避免整页刷新（侧边栏保持不动）
    const currentFile = location.pathname.split('/').pop() || 'index.html';
    document.querySelectorAll('#globalNav a[href]').forEach(link => {
      link.addEventListener('click', (e) => {
        const href = link.getAttribute('href') || '';
        if (!href || href.startsWith('#') || href.startsWith('http')) return;
        if (link.target === '_blank') return;
        try {
          const url = new URL(href, location.href);
          const targetFile = url.pathname.split('/').pop() || 'index.html';
          if (targetFile !== currentFile) return; // 跨页面不拦截
          e.preventDefault();
          history.pushState({}, '', url.href);
          if (typeof window.__SIDEBAR_NAV__ === 'function') {
            window.__SIDEBAR_NAV__(url);
          }
          // 关闭移动端菜单
          const mm = document.getElementById('navMobileMenu');
          if (mm) mm.classList.add('hidden');
          window.scrollTo({ top: 0, behavior: 'smooth' });
        } catch (err) { /* 放行原生导航 */ }
      });
    });

    // 移动端菜单
    const mobileBtn = document.getElementById('navMobileBtn');
    const mobileMenu = document.getElementById('navMobileMenu');
    if (mobileBtn) {
      mobileBtn.addEventListener('click', () => mobileMenu.classList.toggle('hidden'));
    }

    // 退出按钮
    function bindLogout(btn) {
      if (!btn) return;
      btn.addEventListener('click', () => {
        const token = localStorage.getItem(TOKEN_KEY);
        // keepalive: true 让请求在页面卸载后仍能送达，不阻塞导航，避免 ERR_ABORTED
        if (token) {
          fetch('/pact-api/auth/logout', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token },
            keepalive: true,
          }).catch(() => {});
        }
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(USER_KEY);
        window.location.href = 'login.html';
      });
    }
    bindLogout(document.getElementById('navLogoutBtn'));
    bindLogout(document.getElementById('navLogoutBtnMobile'));

    // 重新绑定主题
    if (window.QitujianyueTheme) {
      window.QitujianyueTheme.apply(window.QitujianyueTheme.get());
    }

    // 渲染 Lucide 图标
    if (window.LucideIcon) {
      LucideIcon.refresh();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', inject);
  } else {
    inject();
  }
})();

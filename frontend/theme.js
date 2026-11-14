/* 启途鉴约 · 深色模式切换 */
(function () {
  const KEY = 'qitujianyue_theme';
  const root = document.documentElement;

  function getTheme() {
    const saved = localStorage.getItem(KEY);
    if (saved) return saved;
    return 'light'; // 默认浅色模式
  }

  function applyTheme(theme) {
    root.setAttribute('data-theme', theme);
    localStorage.setItem(KEY, theme);
    // 同步所有切换按钮图标
    document.querySelectorAll('.theme-toggle').forEach(btn => {
      btn.innerHTML = theme === 'dark'
        ? '<svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z"></path></svg>'
        : '<svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z"></path></svg>';
    });
  }

  function toggleTheme() {
    applyTheme(getTheme() === 'dark' ? 'light' : 'dark');
  }

  function bindToggles() {
    // 事件委托：监听 document 上的 click，匹配 .theme-toggle
    document.addEventListener('click', function(e) {
      if (e.target.closest('.theme-toggle')) {
        toggleTheme();
      }
    });
  }

  // 初始应用（等 DOM 就绪后再设置按钮图标）
  function init() {
    const theme = getTheme();
    applyTheme(theme);
    bindToggles();
    // 延迟重设，防止被其他脚本覆盖（如 CDN 注入的 dark mode 检测）
    setTimeout(() => {
      const current = getTheme();
      if (root.getAttribute('data-theme') !== current) {
        applyTheme(current);
      }
    }, 50);
    setTimeout(() => {
      const current = getTheme();
      if (root.getAttribute('data-theme') !== current) {
        applyTheme(current);
      }
    }, 300);
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  // 暴露给全局
  window.QitujianyueTheme = { toggle: toggleTheme, get: getTheme, apply: applyTheme };
})();

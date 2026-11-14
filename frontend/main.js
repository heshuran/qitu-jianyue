/* 启途鉴约 · 通用交互：数字滚动 + 动效辅助 */
(function () {
  // 数字滚动增长
  function animateNumber(el) {
    const target = parseFloat(el.dataset.num || el.textContent);
    if (isNaN(target)) return;
    const duration = 1200;
    const start = performance.now();
    const isInt = Number.isInteger(target);

    function tick(now) {
      const elapsed = now - start;
      const progress = Math.min(elapsed / duration, 1);
      // easeOutCubic
      const eased = 1 - Math.pow(1 - progress, 3);
      const current = target * eased;
      el.textContent = isInt ? Math.round(current) : current.toFixed(1);
      if (progress < 1) requestAnimationFrame(tick);
      else el.textContent = isInt ? target : target.toFixed(1);
    }
    requestAnimationFrame(tick);
  }

  function initNumbers() {
    document.querySelectorAll('[data-num], .num, .score, .metric').forEach(el => {
      if (el.dataset.animated) return;
      el.dataset.animated = '1';
      const text = el.textContent.trim();
      if (/^-?\d+(\.\d+)?$/.test(text)) {
        el.dataset.num = text;
        animateNumber(el);
      }
    });
  }

  // 评分环加载动画（给有 stroke-dashoffset 的 circle 添加）
  function initRings() {
    document.querySelectorAll('circle[stroke-dashoffset]').forEach(c => {
      if (c.classList.contains('ring-load')) return;
      c.classList.add('ring-load');
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => { initNumbers(); initRings(); });
  } else {
    initNumbers();
    initRings();
  }

  // 暴露给动态内容调用
  window.QitujianyueUI = { animateNumber, initNumbers };
})();

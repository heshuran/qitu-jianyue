/* 启途鉴约 · 统一图标系统
 * 基于 Lucide 图标库，通过 CDN 加载
 * 用法：<i data-lucide="home" class="icon-sm"></i>
 * 在 DOM 准备后调用 LucideIcon.init() 自动替换
 */
var LucideIcon = (function () {
  // 优先加载本地库（离线可用、不依赖外网 CDN），失败时再回退 unpkg
  var CDN_LOCAL = 'lib/lucide.min.js';
  var CDN_REMOTE = 'https://unpkg.com/lucide@0.453.0/dist/umd/lucide.min.js';

  // Emoji → Lucide 图标名映射
  var EMOJI_MAP = {
    '🎓': 'graduation-cap',
    '🌱': 'sprout',
    '💼': 'briefcase',
    '🔄': 'refresh-cw',
    '🚀': 'rocket',
    '✨': 'sparkles',
    '💻': 'laptop',
    '🏭': 'factory',
    '🛎️': 'concierge-bell',
    '💰': 'wallet',
    '📚': 'book-open',
    '📌': 'pin',
    '📝': 'file-text',
    '📄': 'file',
    '📋': 'clipboard-list',
    '⏰': 'clock',
    '🤝': 'handshake',
    '🔒': 'lock',
    '✅': 'check-check',
    '❌': 'x-circle',
    '❓': 'help-circle',
    '💡': 'lightbulb',
    '🥇': 'medal',
    '🥈': 'award',
    '🥉': 'award',
    '🎯': 'target',
    '⭐': 'star',
    '🔔': 'bell',
    '⚙️': 'settings',
    '🔍': 'search',
    '📊': 'bar-chart-3',
    '⚖️': 'scale',
    '🏠': 'house',
    '👤': 'user',
    '💬': 'message-circle',
    '🚪': 'door-open',
    '📄': 'file-text',
    '📝': 'pen-line',
  };

  function loadScript(url) {
    return new Promise(function (resolve, reject) {
      if (window.lucide) { resolve(); return; }
      var s = document.createElement('script');
      s.src = url;
      s.onload = resolve;
      s.onerror = reject;
      document.head.appendChild(s);
    });
  }

  // 依次尝试本地库 → 远程 CDN
  function loadLucide() {
    if (window.lucide) return Promise.resolve();
    return loadScript(CDN_LOCAL).catch(function () {
      return loadScript(CDN_REMOTE);
    });
  }

  // 将文本中的 Emoji 替换为 <i data-lucide> 标签
  function replaceEmojis(root) {
    root = root || document.body;
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null, false);
    var nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);

    nodes.forEach(function (node) {
      var text = node.textContent;
      var changed = false;
      Object.keys(EMOJI_MAP).forEach(function (emoji) {
        if (text.indexOf(emoji) !== -1) {
          changed = true;
          text = text.split(emoji).join('\u0000LUCIDE:' + EMOJI_MAP[emoji] + '\u0000');
        }
      });
      if (changed) {
        var parts = text.split('\u0000');
        var frag = document.createDocumentFragment();
        parts.forEach(function (part) {
          if (part.indexOf('LUCIDE:') === 0) {
            var name = part.slice(7);
            var i = document.createElement('i');
            i.setAttribute('data-lucide', name);
            i.className = 'icon-inline';
            frag.appendChild(i);
          } else if (part) {
            frag.appendChild(document.createTextNode(part));
          }
        });
        node.parentNode.replaceChild(frag, node);
      }
    });
  }

  // 初始化：加载 Lucide → 替换 Emoji → 渲染图标
  function init() {
    loadLucide().then(function () {
      replaceEmojis();
      if (window.lucide) {
        lucide.createIcons({
          attrs: { 'stroke-width': 2, width: 20, height: 20 }
        });
      }
    }).catch(function () {
      console.warn('[LucideIcon] 图标库加载失败，图标将显示为占位符');
    });
  }

  // 动态渲染：DOM 插入新内容后调用
  function refresh(root) {
    if (root) replaceEmojis(root);
    if (window.lucide) {
      lucide.createIcons({
        attrs: { 'stroke-width': 2, width: 20, height: 20 }
      });
    }
  }

  // 获取图标 SVG 字符串（供 JS 动态生成 HTML 时使用）
  function svg(name, cls) {
    var icon = window.lucide && window.lucide.icons && window.lucide.icons[name];
    if (!icon) return '';
    var inner = icon[2] ? icon[2].map(function (item) {
      return typeof item === 'string' ? item : '';
    }).join('') : '';
    return '<svg class="' + (cls || 'w-4 h-4') + '" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + inner + '</svg>';
  }

  // 自动初始化：页面无需各自调用 LucideIcon.init()
  // DOM 就绪即渲染静态图标；动态注入的内容仍由各页面调用 refresh() 补渲染
  function autoInit() {
    init();
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', autoInit);
  } else {
    autoInit();
  }

  return { init: init, refresh: refresh, svg: svg, EMOJI_MAP: EMOJI_MAP };
})();

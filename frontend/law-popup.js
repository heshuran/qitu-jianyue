/* 启途鉴约 · 法条引用弹窗 v1
 * 用法：
 *   1) 文本包装：window.LawRef.wrap(已转义文本) => 把《法名》第X条 变成可点击元素
 *   2) 直接打开：window.LawRef.open('劳动合同法', '第八十二条')
 * 数据来源：law-data.js（首次点击时懒加载，不影响首屏）
 */
(function () {
  var DATA_URL = 'law-data.js?v=2';
  var loading = false;
  var waiters = [];

  function ensureData(cb) {
    if (window.LAW_DATA && window.LAW_DATA.length) { cb(); return; }
    waiters.push(cb);
    if (loading) return;
    loading = true;
    var s = document.createElement('script');
    s.src = DATA_URL;
    s.onload = flush;
    s.onerror = flush;
    document.head.appendChild(s);
  }

  function flush() {
    var list = waiters;
    waiters = [];
    for (var i = 0; i < list.length; i++) {
      try { list[i](); } catch (e) { /* ignore */ }
    }
  }

  // 找出《法名》第X条 对应的原文；找不到返回 null
  function findArticle(lawName, artNo) {
    var data = window.LAW_DATA || [];
    var name = String(lawName || '').replace(/中华人民共和国/g, '').replace(/[《》\s]/g, '');
    if (!artNo) {
      // 只给了法规名：返回该法规第一条，便于用户感知已收录
      for (var k = 0; k < data.length; k++) {
        if (name && data[k].title.indexOf(name) === 0) return data[k];
      }
      return null;
    }
    var suffix = '第' + artNo + '条';
    var best = null, bestScore = 0;
    for (var i = 0; i < data.length; i++) {
      var d = data[i];
      if (d.title.slice(-suffix.length) !== suffix) continue;
      var score = 0;
      if (name && d.title.indexOf(name) === 0) {
        score = name.length;
      } else if (name && name.indexOf('解释') >= 0 && d.title.indexOf('解释') >= 0) {
        score = 3;
      } else if (name && d.title.indexOf(name.slice(0, 4)) === 0) {
        score = 1;
      }
      if (score > bestScore) { bestScore = score; best = d; }
    }
    return bestScore > 0 ? best : null;
  }

  function esc(t) {
    return String(t == null ? '' : t)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  // 把文本里的《法名》第X条 包成可点击 span（入参需已是转义后的文本）
  function wrap(escapedText) {
    return String(escapedText == null ? '' : escapedText).replace(
      /《([^》\n]{2,40})》(第[一二三四五六七八九十百千零\d]+条)?/g,
      function (m, law, art) {
        var no = art ? art.replace(/^第/, '').replace(/条$/, '') : '';
        return '<span class="lp-ref" data-law-name="' + law + '" data-law-art="' + no +
          '" title="点击查看法条原文">' + m + '</span>';
      }
    );
  }

  function injectStyle() {
    if (document.getElementById('lp-style')) return;
    var css = ''
      + '.lp-ref{color:#0353a4;border-bottom:1px dashed rgba(3,83,164,.55);cursor:pointer;transition:color .2s,border-color .2s}'
      + '.lp-ref:hover{color:#007bff;border-bottom-color:#007bff}'
      + '#lp-overlay{position:fixed;inset:0;z-index:9999;display:none;background:rgba(15,23,42,.12);pointer-events:none}'
      + '#lp-overlay.lp-show{display:block}'
      + '#lp-card{position:fixed;z-index:10000;background:#fff;border-radius:14px;pointer-events:auto;'
      + 'box-shadow:0 18px 48px rgba(15,23,42,.22),0 0 0 1px rgba(15,23,42,.06);width:460px;'
      + 'max-width:calc(100vw - 24px);max-height:min(62vh,560px);display:flex;flex-direction:column;'
      + 'overflow:hidden;animation:lp-in .16s ease-out}'
      + '@keyframes lp-in{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}'
      + '.lp-head{display:flex;align-items:center;justify-content:space-between;padding:18px 24px;border-bottom:1px solid #f1f5f9}'
      + '.lp-title{font-size:17px;font-weight:700;color:#0a192f;margin:0}'
      + '.lp-close{border:0;background:transparent;font-size:22px;line-height:1;color:#94a3b8;cursor:pointer;padding:0 4px}'
      + '.lp-close:hover{color:#475569}'
      + '.lp-body{padding:20px 24px 24px;overflow-y:auto}'
      + '.lp-tag{display:inline-block;font-size:12px;color:#007bff;background:rgba(0,123,255,.08);'
      + 'border-radius:999px;padding:3px 10px;margin-bottom:14px}'
      + '.lp-text{font-size:14px;line-height:1.9;color:#334155;white-space:pre-line;margin:0}'
      + '.lp-explain{margin-top:18px;background:rgba(0,123,255,.05);border-radius:12px;padding:14px 16px}'
      + '.lp-explain h4{margin:0 0 8px;font-size:13px;font-weight:600;color:#007bff}'
      + '.lp-explain p{margin:0;font-size:13px;line-height:1.8;color:#475569}'
      + '.lp-empty p{font-size:14px;line-height:1.9;color:#475569;margin:0 0 12px}'
      + '.lp-empty a{color:#007bff;font-size:14px;text-decoration:none}'
      + '.lp-empty a:hover{text-decoration:underline}';
    var st = document.createElement('style');
    st.id = 'lp-style';
    st.textContent = css;
    document.head.appendChild(st);
  }

  function root() {
    var el = document.getElementById('lp-overlay');
    if (el) return el;
    injectStyle();
    el = document.createElement('div');
    el.id = 'lp-overlay';
    el.innerHTML = '<div id="lp-card"></div>';
    document.body.appendChild(el);
    el.addEventListener('click', function (e) {
      if (e.target === el) close();
    });
    return el;
  }

  function close() {
    var el = document.getElementById('lp-overlay');
    if (el) el.classList.remove('lp-show');
  }

  var anchorEl = null;

  // 让卡片贴着被点击的法条显示：优先在正上方居中，上方放不下再翻到下方，并夹在视口内
  function place() {
    var card = document.getElementById('lp-card');
    if (!card) return;
    var vw = window.innerWidth, vh = window.innerHeight;
    var cw = card.offsetWidth, ch = card.offsetHeight;
    var left, top;
    if (anchorEl && anchorEl.getBoundingClientRect) {
      var r = anchorEl.getBoundingClientRect();
      left = r.left + r.width / 2 - cw / 2;
      top = r.top - ch - 10;
      if (top < 12) {
        var below = r.bottom + 10;
        top = (below + ch <= vh - 12) ? below : Math.max(12, vh - ch - 12);
      }
    } else {
      left = (vw - cw) / 2;
      top = Math.max(12, (vh - ch) / 2);
    }
    left = Math.max(12, Math.min(left, vw - cw - 12));
    card.style.left = left + 'px';
    card.style.top = top + 'px';
  }

  function show(inner, title) {
    var el = root();
    el.classList.add('lp-show');
    var card = document.getElementById('lp-card');
    card.innerHTML =
      '<div class="lp-head"><h3 class="lp-title">' + title + '</h3>' +
      '<button class="lp-close" type="button" aria-label="关闭">&times;</button></div>' +
      '<div class="lp-body">' + inner + '</div>';
    card.querySelector('.lp-close').onclick = close;
    place();
    var body = el.querySelector('.lp-body');
    if (body) body.scrollTop = 0;
  }

  function open(lawName, artNo, anchor) {
    anchorEl = anchor || null;
    ensureData(function () {
      var d = findArticle(lawName, artNo);
      if (!d) {
        var q = lawName + (artNo ? '第' + artNo + '条' : '');
        show('<div class="lp-empty"><p>本地法条库暂未收录「' + esc(q) +
          '」。可到法律知识库按关键词检索，或查看已收录的同类条文。</p>' +
          '<a href="law-library.html?q=' + encodeURIComponent(lawName) + '">前往法律知识库搜索「' +
          esc(lawName) + '」→</a></div>', esc(lawName + (artNo ? ' 第' + artNo + '条' : '')));
        return;
      }
      show(
        '<span class="lp-tag">' + esc(d.category) + '</span>' +
        '<p class="lp-text">' + esc(d.content) + '</p>' +
        '<div class="lp-explain"><h4>适用说明</h4><p>' +
        esc(d.explain || '本条展示法律原文，通俗解读持续补充中。') + '</p></div>',
        esc(d.title)
      );
    });
  }

  // 直接展示一条已知法条（知识库列表点卡片用，标题/原文/解读都已就绪，无需再查）
  function showArticle(law, anchor) {
    anchorEl = anchor || null;
    show(
      '<span class="lp-tag">' + esc(law.category || '') + '</span>' +
      '<p class="lp-text">' + esc(law.content || '') + '</p>' +
      '<div class="lp-explain"><h4>适用说明</h4><p>' +
      esc(law.explain || '本条展示法律原文，通俗解读持续补充中。') + '</p></div>',
      esc(law.title || '')
    );
  }

  document.addEventListener('click', function (e) {
    var t = e.target;
    while (t && t !== document.body) {
      if (t.className && String(t.className).indexOf('lp-ref') >= 0) {
        e.preventDefault();
        e.stopPropagation();
        open(t.getAttribute('data-law-name'), t.getAttribute('data-law-art'), t);
        return;
      }
      t = t.parentNode;
    }
  });

  function reposition() {
    var el = document.getElementById('lp-overlay');
    if (el && el.classList.contains('lp-show')) place();
  }
  window.addEventListener('scroll', reposition, true);
  window.addEventListener('resize', reposition);

  // 点弹窗以外的地方关闭；点到触发它的元素或别的法条则不关（由点击逻辑切换内容）
  document.addEventListener('click', function (e) {
    var el = document.getElementById('lp-overlay');
    if (!el || !el.classList.contains('lp-show')) return;
    var card = document.getElementById('lp-card');
    if (card && card.contains(e.target)) return;
    if (anchorEl && anchorEl.contains && anchorEl.contains(e.target)) return;
    var t = e.target;
    while (t && t !== document.body) {
      if (t.className && String(t.className).indexOf('lp-ref') >= 0) return;
      t = t.parentNode;
    }
    close();
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') close();
  });

  window.LawRef = { wrap: wrap, open: open, showArticle: showArticle, close: close };
})();

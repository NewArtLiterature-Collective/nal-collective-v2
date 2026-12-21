// 《新儿童文学研究》网络版：中英文界面切换、复制引用格式
(function () {
  var d = document.documentElement;
  function setLang(l) {
    d.className = 'lang-' + l;
    d.lang = l === 'en' ? 'en' : 'zh-Hans';
    var t = document.body.getAttribute('data-title-' + l);
    if (t) document.title = t;
    try { localStorage.setItem('ncls-lang', l); } catch (e) { /* 忽略 */ }
  }
  setLang(d.className.indexOf('lang-en') >= 0 ? 'en' : 'zh');
  document.querySelectorAll('.langsw [data-lang]').forEach(function (b) {
    b.addEventListener('click', function () { setLang(b.getAttribute('data-lang')); });
  });
  document.querySelectorAll('button.copy').forEach(function (b) {
    b.addEventListener('click', function () {
      var el = Array.prototype.filter.call(document.querySelectorAll(b.getAttribute('data-copy')), function (x) { return x.offsetParent !== null; })[0];
      if (!el) return;
      var text = el.innerText.trim();
      var done = function () {
        var old = b.innerHTML;
        b.textContent = d.className.indexOf('lang-en') >= 0 ? 'Copied' : '已复制';
        setTimeout(function () { b.innerHTML = old; }, 1500);
      };
      if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, function () {});
      else { var r = document.createRange(); r.selectNodeContents(el); var s = getSelection(); s.removeAllRanges(); s.addRange(r); }
    });
  });
})();

// Envolve tabelas largas num quadro com rolagem horizontal, só quando não cabem.
(function () {
  'use strict';
  function scrollableParent(el) {
    for (var p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      var ov = getComputedStyle(p).overflowX;
      if (ov === 'auto' || ov === 'scroll') return true;
      if (p.tagName === 'DIALOG') break;
    }
    return false;
  }
  function wrap() {
    document.querySelectorAll('main table, dialog table').forEach(function (table) {
      if (table.closest('.rsp-scroll') || table.dataset.noScroll !== undefined) return;
      var box = table.parentElement;
      if (!box || table.scrollWidth <= box.clientWidth + 1) return;
      if (scrollableParent(table)) return;
      var div = document.createElement('div');
      div.className = 'rsp-scroll';
      box.insertBefore(div, table);
      div.appendChild(table);
    });
  }
  var timer = null;
  function later() { clearTimeout(timer); timer = setTimeout(wrap, 150); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wrap); else wrap();
  window.addEventListener('load', wrap);
  window.addEventListener('resize', later);
  document.addEventListener('toggle', later, true);
})();

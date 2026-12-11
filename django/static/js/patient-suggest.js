/* Patient suggestions while typing: "Jul" -> Julia, Juliana, Juliano, Julio...
   1) Search boxes marked data-patient-suggest ask the server and open the patient on click.
   2) Long patient <select>s (name=customer/patient) become a type-to-filter box, no server call. */
(function () {
  'use strict';
  var script = document.currentScript;
  var URL_ = script && script.getAttribute('data-url');
  var uid = 0;

  function fold(text) {
    return (text || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  }
  function esc(text) {
    return String(text).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  // Bold the typed part at the start of whichever word matched.
  function mark(name, query) {
    var f = fold(name), q = fold(query).trim();
    if (!q) return esc(name);
    var at = f.indexOf(q) === 0 ? 0 : f.indexOf(' ' + q);
    if (at < 0) return esc(name);
    if (at > 0) at += 1;
    return esc(name.slice(0, at)) + '<strong>' + esc(name.slice(at, at + q.length)) + '</strong>' + esc(name.slice(at + q.length));
  }
  function rank(name, query) {
    var f = fold(name), q = fold(query).trim();
    if (!q) return 2;
    if (f.indexOf(q) === 0) return 0;
    if (f.indexOf(' ' + q) >= 0) return 1;
    return -1;
  }

  // Shared dropdown behaviour: arrows, Enter, Esc, click.
  function Dropdown(input, onPick) {
    var list = document.createElement('ul');
    list.className = 'ps-list';
    list.id = 'ps-list-' + (++uid);
    list.setAttribute('role', 'listbox');
    list.hidden = true;
    var wrap = document.createElement('div');
    wrap.className = 'ps-wrap';
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    wrap.appendChild(list);
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-controls', list.id);
    input.setAttribute('aria-expanded', 'false');
    input.setAttribute('autocomplete', 'off');
    var items = [], active = -1;

    function setActive(i) {
      active = i;
      Array.prototype.forEach.call(list.children, function (li, n) {
        li.classList.toggle('is-active', n === i);
        li.setAttribute('aria-selected', n === i ? 'true' : 'false');
        if (n === i) { input.setAttribute('aria-activedescendant', li.id); li.scrollIntoView({ block: 'nearest' }); }
      });
      if (i < 0) input.removeAttribute('aria-activedescendant');
    }
    function close() { list.hidden = true; input.setAttribute('aria-expanded', 'false'); setActive(-1); }
    function show(rows, query, emptyText) {
      items = rows;
      list.innerHTML = '';
      rows.forEach(function (row, n) {
        var li = document.createElement('li');
        li.id = list.id + '-' + n;
        li.setAttribute('role', 'option');
        li.className = row.extra ? 'ps-more' : '';
        li.innerHTML = row.extra ? esc(row.label) : '<span>' + mark(row.name, query) + '</span>' + (row.meta ? '<small>' + esc(row.meta) + '</small>' : '');
        li.addEventListener('mousedown', function (e) { e.preventDefault(); onPick(row); close(); });
        list.appendChild(li);
      });
      if (!rows.length && emptyText) {
        var li = document.createElement('li');
        li.className = 'ps-empty';
        li.textContent = emptyText;
        list.appendChild(li);
      }
      var open = rows.length || emptyText;
      list.hidden = !open;
      input.setAttribute('aria-expanded', open ? 'true' : 'false');
      setActive(rows.length ? 0 : -1);
    }
    input.addEventListener('keydown', function (e) {
      if (list.hidden) return;
      if (e.key === 'ArrowDown') { e.preventDefault(); setActive(Math.min(active + 1, items.length - 1)); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(Math.max(active - 1, 0)); }
      else if (e.key === 'Escape') { close(); }
      else if (e.key === 'Enter' && active >= 0 && items[active]) { e.preventDefault(); onPick(items[active]); close(); }
    });
    input.addEventListener('blur', function () { setTimeout(close, 120); });
    return { show: show, close: close };
  }

  // 1) Server-backed search boxes.
  function remote(input) {
    if (!URL_ || input.dataset.psReady) return;
    input.dataset.psReady = '1';
    var timer = null, ctrl = null, form = input.form;
    var drop = Dropdown(input, function (row) {
      if (row.extra) { if (form) form.submit(); return; }
      window.location.href = row.url;
    });
    function run() {
      var q = input.value.trim();
      if (q.length < 2) { drop.close(); return; }
      if (ctrl) ctrl.abort();
      ctrl = window.AbortController ? new AbortController() : null;
      var inactive = form && form.querySelector('input[name="inativos"]:checked') ? '&inativos=1' : '';
      fetch(URL_ + '?q=' + encodeURIComponent(q) + inactive, { credentials: 'same-origin', signal: ctrl && ctrl.signal, headers: { 'X-Requested-With': 'fetch' } })
        .then(function (r) { return r.ok ? r.json() : { results: [] }; })
        .then(function (data) {
          if (input.value.trim() !== q) return;
          var rows = (data.results || []).map(function (p) { return { name: p.name, meta: p.phone, url: p.url }; });
          if (rows.length && form) rows.push({ extra: true, label: 'Ver todos os resultados para "' + q + '"' });
          drop.show(rows, q, 'Nenhum paciente começa com "' + q + '"');
        })
        .catch(function () {});
    }
    input.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(run, 160); });
    input.addEventListener('focus', function () { if (input.value.trim().length >= 2) run(); });
  }

  // 2) Long patient selects become a type-to-filter box.
  function local(select) {
    if (select.dataset.psReady || select.multiple || select.options.length < 9) return;
    select.dataset.psReady = '1';
    var options = Array.prototype.filter.call(select.options, function (o) { return o.value; });
    var input = document.createElement('input');
    input.type = 'search';
    input.className = 'ps-select-input';
    input.placeholder = 'Digite o nome para buscar';
    var label = select.closest('label');
    input.setAttribute('aria-label', label ? label.textContent.trim().split('\n')[0] : 'Paciente');
    var chosen = select.selectedOptions && select.selectedOptions[0];
    if (chosen && chosen.value) input.value = chosen.text;
    select.parentNode.insertBefore(input, select);
    select.classList.add('ps-hidden-select');
    select.tabIndex = -1;
    var drop = Dropdown(input, function (row) {
      select.value = row.value;
      input.value = row.name;
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    function run() {
      var q = input.value;
      var rows = options.map(function (o) { return { o: o, r: rank(o.text, q) }; })
        .filter(function (x) { return x.r >= 0; })
        .sort(function (a, b) { return a.r - b.r || a.o.text.localeCompare(b.o.text, 'pt-BR'); })
        .slice(0, 12)
        .map(function (x) { return { name: x.o.text, value: x.o.value }; });
      drop.show(rows, q, q.trim() ? 'Nenhum paciente começa com "' + q.trim() + '"' : '');
    }
    input.addEventListener('input', function () {
      if (select.value && input.value !== (select.selectedOptions[0] || {}).text) {
        select.value = '';
        select.dispatchEvent(new Event('change', { bubbles: true }));
      }
      run();
    });
    input.addEventListener('focus', function () { if (input.value) input.select(); run(); });
    select.addEventListener('invalid', function () { input.focus(); });
    select.addEventListener('change', function () {
      var o = select.selectedOptions[0];
      if (o && o.value && input.value !== o.text) input.value = o.text;
    });
  }

  function init(root) {
    (root || document).querySelectorAll('input[data-patient-suggest]').forEach(remote);
    (root || document).querySelectorAll('select[name="customer"]:not([data-patients]), select[name="patient"]:not([data-patients]), select[data-patient-select]').forEach(local);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { init(); });
  else init();
  window.ApPatientSuggest = { init: init };
})();

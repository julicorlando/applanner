/* Layout Barber & Salão: busca de cliente no agendamento (nome em qualquer parte, sem acento, ou telefone)
   e cadastro rápido sem sair da página. O <select name="customer"> original continua sendo o valor enviado. */
(function () {
  'use strict';
  var script = document.currentScript;
  var URL_ = script && script.getAttribute('data-url');
  var select = document.querySelector('form select[name="customer"]');
  if (!URL_ || !select || !select.form || !select.form.querySelector('[name="service"]') || select.dataset.bxc) return;
  select.dataset.bxc = '1';
  select.dataset.patients = 'barber'; // o filtro genérico não deve montar outro campo aqui
  var form = select.form;
  var all = null, loading = null, active = -1, shown = [];

  function fold(t) { return (t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(); }
  function digits(t) { return (t || '').replace(/\D/g, ''); }
  function esc(t) { return String(t).replace(/[&<>"']/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]; }); }
  function phoneLabel(p) {
    var d = digits(p); if (d.indexOf('55') === 0 && d.length > 11) d = d.slice(2);
    if (d.length === 11) return '(' + d.slice(0, 2) + ') ' + d.slice(2, 7) + '-' + d.slice(7);
    if (d.length === 10) return '(' + d.slice(0, 2) + ') ' + d.slice(2, 6) + '-' + d.slice(6);
    return p || '';
  }
  function initials(n) { var p = (n || '?').trim().split(/\s+/); return ((p[0] || '?')[0] + (p.length > 1 ? p[p.length - 1][0] : '')).toUpperCase(); }
  function since(iso) {
    if (!iso) return 'ainda sem atendimento';
    var days = Math.round((Date.now() - new Date(iso + 'T12:00:00')) / 864e5);
    if (days < 0) return 'tem horário marcado';
    return days === 0 ? 'atendido hoje' : days === 1 ? 'última visita ontem' : 'última visita há ' + days + ' dias';
  }
  function highlight(name, q) {
    var f = fold(name), t = fold(q).trim(), at = t ? f.indexOf(t) : -1;
    if (at < 0) return esc(name);
    return esc(name.slice(0, at)) + '<strong>' + esc(name.slice(at, at + t.length)) + '</strong>' + esc(name.slice(at + t.length));
  }

  // ---- montagem ----
  var label = select.closest('label') || select.parentNode;
  var box = document.createElement('div');
  box.className = 'bxc';
  box.innerHTML =
    '<div class="bxc-chosen" hidden><span class="bxc-av"></span><span class="bxc-info"><b></b><small></small></span><button type="button" class="bxc-change">Trocar</button></div>' +
    '<div class="bxc-search"><svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>' +
    '<input type="search" class="bxc-input" autocomplete="off" placeholder="Buscar cliente por nome ou telefone" role="combobox" aria-expanded="false" aria-autocomplete="list"></div>' +
    '<ul class="bxc-list" role="listbox" hidden></ul>' +
    '<div class="bxc-new" hidden><p class="bxc-new-title">Novo cliente</p>' +
      '<div class="bxc-grid"><label>Nome completo<input name="bxc_name" autocomplete="off" maxlength="150"></label>' +
      '<label>WhatsApp com DDD<input name="bxc_phone" type="tel" inputmode="tel" autocomplete="off" placeholder="(81) 99999-9999"></label>' +
      '<label>Nascimento (opcional)<input name="bxc_birth" type="date"></label></div>' +
      '<p class="bxc-error" role="alert" hidden></p>' +
      '<div class="bxc-actions"><button type="button" class="bxc-save">Cadastrar e selecionar</button><button type="button" class="bxc-cancel">Cancelar</button></div></div>' +
    '<p class="bxc-note" role="status" hidden></p>';
  select.insertAdjacentElement('beforebegin', box);
  select.classList.add('bxc-hidden-select');
  select.tabIndex = -1;
  var input = box.querySelector('.bxc-input'), list = box.querySelector('.bxc-list'), chosen = box.querySelector('.bxc-chosen');
  var panel = box.querySelector('.bxc-new'), err = box.querySelector('.bxc-error'), note = box.querySelector('.bxc-note');
  var listId = 'bxc-list-' + Math.random().toString(36).slice(2, 8);
  list.id = listId; input.setAttribute('aria-controls', listId);
  var label0 = label && label.firstChild && label.firstChild.nodeType === 3 ? label.firstChild.textContent.trim() : 'Cliente';
  input.setAttribute('aria-label', label0 || 'Cliente');

  function load() {
    if (all) return Promise.resolve(all);
    if (!loading) loading = fetch(URL_, {credentials: 'same-origin', headers: {'X-Requested-With': 'fetch'}})
      .then(function (r) { return r.ok ? r.json() : {results: []}; })
      .then(function (d) { all = (d.results || []).map(function (c) { c.f = fold(c.name); c.d = digits(c.phone); return c; }); return all; })
      .catch(function () { all = []; return all; });
    return loading;
  }
  function find(q) {
    var t = fold(q).trim(), dq = digits(q), words = t.split(/\s+/).filter(Boolean);
    if (!t) return all.slice(0, 6);
    return all.map(function (c) {
      var r = -1;
      if (words.length && words.every(function (w) { return c.f.indexOf(w) >= 0; })) {
        r = c.f.indexOf(t) === 0 ? 0 : (' ' + c.f).indexOf(' ' + words[0]) >= 0 ? 1 : 2;
      }
      if (r < 0 && dq.length >= 3 && c.d.indexOf(dq) >= 0) r = 3;
      return {c: c, r: r};
    }).filter(function (x) { return x.r >= 0; })
      .sort(function (a, b) { return a.r - b.r || a.c.name.localeCompare(b.c.name, 'pt-BR'); })
      .slice(0, 8).map(function (x) { return x.c; });
  }
  function setActive(i) {
    active = i;
    Array.prototype.forEach.call(list.children, function (li, n) {
      var on = n === i; li.classList.toggle('is-active', on); li.setAttribute('aria-selected', on ? 'true' : 'false');
      if (on) { input.setAttribute('aria-activedescendant', li.id); li.scrollIntoView({block: 'nearest'}); }
    });
  }
  function close() { list.hidden = true; input.setAttribute('aria-expanded', 'false'); }
  function render() {
    var q = input.value;
    shown = find(q);
    var head = q.trim() ? '' : (shown.length ? '<li class="bxc-head" role="presentation">Atendidos recentemente</li>' : '');
    list.innerHTML = head + shown.map(function (c, n) {
      return '<li role="option" id="' + listId + '-' + n + '" data-i="' + n + '"><span class="bxc-av">' + esc(initials(c.name)) + '</span>' +
        '<span class="bxc-info"><b>' + highlight(c.name, q) + '</b><small>' + esc(phoneLabel(c.phone)) + (c.phone ? ' · ' : '') + esc(since(c.last)) + '</small></span></li>';
    }).join('') +
      (q.trim() && !shown.length ? '<li class="bxc-empty" role="presentation">Nenhum cliente encontrado para “' + esc(q.trim()) + '”.</li>' : '') +
      '<li role="option" class="bxc-add" id="' + listId + '-new" data-new="1"><span class="bxc-av">+</span><span class="bxc-info"><b>Cadastrar novo cliente' +
      (q.trim() ? ' “' + esc(q.trim()) + '”' : '') + '</b><small>Nome e WhatsApp, sem sair do agendamento</small></span></li>';
    list.hidden = false; input.setAttribute('aria-expanded', 'true');
    setActive(shown.length ? 0 : list.querySelectorAll('[role=option]').length - 1);
  }
  function options() { return list.querySelectorAll('[role=option]'); }
  function ensureOption(c) {
    var o = Array.prototype.find.call(select.options, function (x) { return x.value === String(c.id); });
    if (!o) { o = new Option(c.name, c.id); select.add(o); }
    return o;
  }
  function choose(c, message) {
    ensureOption(c);
    select.value = String(c.id);
    select.dispatchEvent(new Event('change', {bubbles: true}));
    chosen.querySelector('.bxc-av').textContent = initials(c.name);
    chosen.querySelector('b').textContent = c.name;
    chosen.querySelector('small').textContent = [phoneLabel(c.phone), since(c.last)].filter(Boolean).join(' · ');
    chosen.hidden = false; box.querySelector('.bxc-search').hidden = true; panel.hidden = true; close();
    note.hidden = !message; note.textContent = message || '';
  }
  function reset() {
    select.value = ''; select.dispatchEvent(new Event('change', {bubbles: true}));
    chosen.hidden = true; note.hidden = true; box.querySelector('.bxc-search').hidden = false;
    input.value = ''; input.focus();
  }
  function openNew() {
    var q = input.value.trim(), d = digits(q);
    panel.querySelector('[name=bxc_name]').value = d.length >= 8 ? '' : q;
    panel.querySelector('[name=bxc_phone]').value = d.length >= 8 ? phoneLabel(d) : '';
    err.hidden = true; panel.hidden = false; close();
    (d.length >= 8 || !q ? panel.querySelector('[name=bxc_name]') : panel.querySelector('[name=bxc_phone]')).focus();
  }
  function pick(li) {
    if (!li) return;
    if (li.dataset.new) return openNew();
    var c = shown[+li.dataset.i]; if (c) choose(c);
  }
  function save() {
    var name = panel.querySelector('[name=bxc_name]').value.trim();
    var phone = panel.querySelector('[name=bxc_phone]').value.trim();
    var birth = panel.querySelector('[name=bxc_birth]').value;
    if (name.length < 2) { err.textContent = 'Informe o nome do cliente.'; err.hidden = false; return; }
    if (digits(phone).length < 10) { err.textContent = 'Informe o WhatsApp com DDD.'; err.hidden = false; return; }
    var button = panel.querySelector('.bxc-save'); button.disabled = true; button.textContent = 'Salvando…';
    var token = form.querySelector('[name=csrfmiddlewaretoken]');
    fetch(URL_, {method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRFToken': token ? token.value : '', 'X-Requested-With': 'fetch'},
      body: JSON.stringify({name: name, phone: phone, birth_date: birth})})
      .then(function (r) { return r.json().catch(function () { return {error: 'Não foi possível cadastrar agora.'}; }); })
      .then(function (d) {
        if (!d.customer) { err.textContent = d.error || 'Não foi possível cadastrar agora.'; err.hidden = false; return; }
        var c = d.customer; c.f = fold(c.name); c.d = digits(c.phone);
        if (all && !all.some(function (x) { return x.id === c.id; })) all.unshift(c);
        choose(c, d.existing ? 'Esse WhatsApp já era de ' + c.name + '. Usamos o cadastro existente.' : 'Cliente cadastrado e selecionado.');
      })
      .catch(function () { err.textContent = 'Sem conexão. Tente de novo.'; err.hidden = false; })
      .then(function () { button.disabled = false; button.textContent = 'Cadastrar e selecionar'; });
  }

  input.addEventListener('focus', function () { load().then(render); });
  input.addEventListener('input', function () { load().then(render); });
  input.addEventListener('keydown', function (e) {
    var items = options();
    if (e.key === 'ArrowDown') { e.preventDefault(); if (list.hidden) return load().then(render); setActive(Math.min(active + 1, items.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(Math.max(active - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); if (!list.hidden) pick(items[active]); }
    else if (e.key === 'Escape') close();
  });
  input.addEventListener('blur', function () { setTimeout(close, 150); });
  list.addEventListener('mousedown', function (e) { var li = e.target.closest('[role=option]'); if (li) { e.preventDefault(); pick(li); } });
  chosen.querySelector('.bxc-change').addEventListener('click', reset);
  panel.querySelector('.bxc-save').addEventListener('click', save);
  panel.querySelector('.bxc-cancel').addEventListener('click', function () { panel.hidden = true; input.focus(); });
  panel.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); save(); } if (e.key === 'Escape') { panel.hidden = true; input.focus(); } });
  panel.querySelector('[name=bxc_phone]').addEventListener('input', function (e) {
    var d = digits(e.target.value).slice(0, 11);
    e.target.value = d.length > 6 ? '(' + d.slice(0, 2) + ') ' + d.slice(2, d.length - 4) + '-' + d.slice(-4) : d.length > 2 ? '(' + d.slice(0, 2) + ') ' + d.slice(2) : d;
  });
  select.addEventListener('invalid', function () { input.focus(); });

  // agendamento existente ou cliente vindo pela URL: mostra já escolhido
  var current = select.selectedOptions && select.selectedOptions[0];
  if (current && current.value) {
    load().then(function () {
      var c = all.find(function (x) { return String(x.id) === current.value; }) || {id: current.value, name: current.text, phone: '', last: ''};
      choose(c);
    });
  }
})();

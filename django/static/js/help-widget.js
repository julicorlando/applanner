(function () {
  'use strict';
  var root = document.querySelector('[data-help-root]');
  if (!root || typeof root.showModal !== 'function') return;
  var $ = function (sel) { return root.querySelector(sel); };
  var input = $('[data-help-input]'), list = $('[data-help-results]'), label = $('[data-help-label]');
  var empty = $('[data-help-empty]'), emptyText = $('[data-help-empty-text]');
  var searchView = $('[data-help-search-view]'), articleView = $('[data-help-article-view]');
  var heading = $('[data-help-heading]'), back = $('[data-help-back]'), after = $('[data-help-after]');
  var feedbackBox = $('[data-help-feedback]'), goto = $('[data-help-goto]');
  var path = location.pathname, supportUrl = '', current = null, questionId = null, timer = null, seq = 0, lastResults = [];
  var FOLLOW_KEY = 'applanner-help-follow';

  function store(get, value) {
    try {
      if (get) return JSON.parse(sessionStorage.getItem(FOLLOW_KEY) || 'null');
      if (value) sessionStorage.setItem(FOLLOW_KEY, JSON.stringify(value)); else sessionStorage.removeItem(FOLLOW_KEY);
    } catch (e) { return null; }
  }

  function setSupport(url) {
    if (!url) return;
    supportUrl = url;
    root.querySelectorAll('[data-help-support]').forEach(function (a) { a.href = url; });
  }

  function getJSON(url) {
    return fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
  }

  function post(url, body) {
    return fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': root.dataset.csrf },
      body: JSON.stringify(body || {})
    }).catch(function () {});
  }

  function render(results, text) {
    lastResults = results;
    list.textContent = '';
    label.textContent = text || '';
    label.hidden = !text;
    results.forEach(function (item) {
      var li = document.createElement('li'), b = document.createElement('button'), t = document.createElement('strong'), s = document.createElement('span');
      b.type = 'button'; t.textContent = item.title; s.textContent = item.summary;
      b.append(t, s);
      b.addEventListener('click', function () { showArticle(item); });
      li.append(b); list.append(li);
    });
    empty.hidden = results.length > 0;
  }

  function showSearch() {
    current = null;
    articleView.hidden = true; searchView.hidden = false; back.hidden = true;
    heading.textContent = 'Como posso ajudar?';
    input.focus();
  }

  function showArticle(item) {
    current = item;
    heading.textContent = item.title;
    $('[data-help-summary]').textContent = item.summary;
    var steps = $('[data-help-steps]'); steps.textContent = '';
    item.steps.forEach(function (step) { var li = document.createElement('li'); li.textContent = step; steps.append(li); });
    var tip = $('[data-help-tip]'); tip.textContent = item.tip ? '💡 ' + item.tip : ''; tip.hidden = !item.tip;
    var here = item.url && item.url.split('?')[0] === path;
    goto.hidden = !item.url || here;
    if (item.url) { goto.href = item.url; goto.textContent = item.url_label || 'Ir para a tela'; }
    feedbackBox.hidden = false; after.hidden = true; after.textContent = '';
    searchView.hidden = true; articleView.hidden = false; back.hidden = false;
    articleView.scrollTop = 0;
    post(root.dataset.opened.replace('SLUG', encodeURIComponent(item.slug)));
  }

  function suggest() {
    getJSON(root.dataset.suggest + '?path=' + encodeURIComponent(path)).then(function (data) {
      setSupport(data.support_url);
      if (!input.value.trim()) render(data.results, 'Sugestões para esta tela');
    }).catch(function () {});
  }

  function search(final) {
    var q = input.value.trim();
    if (q.length < 2) { suggest(); return; }
    var mine = ++seq;
    if (final) { label.hidden = false; label.textContent = 'Procurando…'; }
    getJSON(root.dataset.search + '?q=' + encodeURIComponent(q) + '&path=' + encodeURIComponent(path) + (final ? '&final=1' : ''))
      .then(function (data) {
        if (mine !== seq) return;
        setSupport(data.support_url);
        if (final) questionId = data.question;
        var text = data.source === 'ai' ? 'Encontrei isto para você'
          : data.source === 'none' && data.results.length ? 'Não achei exatamente. Talvez seja um destes:'
          : data.results.length ? 'Resultados' : '';
        emptyText.textContent = final
          ? 'Não encontrei um tutorial para isso. Tente com outras palavras ou fale com o suporte.'
          : 'Nenhum tutorial com essas palavras. Aperte Enter para eu procurar melhor.';
        render(data.results, text);
        if (final && data.results.length === 1) showArticle(data.results[0]);
      })
      .catch(function () { if (mine === seq) { render([], ''); emptyText.textContent = 'Não consegui buscar agora. Tente de novo em instantes.'; } });
  }

  function open() {
    if (root.open) return;
    root.showModal();
    if (current) return;
    if (!input.value.trim()) suggest();
    setTimeout(function () { input.focus(); }, 30);
  }

  function vote(yes) {
    if (!current) return;
    post(root.dataset.feedback, { article: current.slug, helpful: yes, question: questionId });
    feedbackBox.hidden = true; after.hidden = false; after.textContent = '';
    var p = document.createElement('p');
    if (yes) {
      p.textContent = 'Que bom! 😊 Obrigado pelo retorno.';
      after.append(p);
      return;
    }
    p.textContent = 'Poxa. Veja outros tutoriais ou fale com a nossa equipe:';
    var others = document.createElement('button'); others.type = 'button'; others.className = 'help-btn'; others.textContent = 'Ver outros resultados';
    others.addEventListener('click', function () { showSearch(); render(lastResults.filter(function (r) { return r !== current; }), 'Outros tutoriais'); });
    var wrap = document.createElement('div'); wrap.className = 'help-actions'; wrap.append(others);
    if (supportUrl) {
      var a = document.createElement('a'); a.className = 'help-btn is-primary'; a.href = supportUrl; a.target = '_blank'; a.rel = 'noopener'; a.textContent = 'Falar com o suporte';
      wrap.append(a);
    }
    after.append(p, wrap);
  }

  // Passo a passo que acompanha o usuário depois de "Ir para a tela".
  var follow = document.querySelector('[data-help-follow]');
  function showFollow(item) {
    if (!follow || !item) return;
    follow.querySelector('[data-help-follow-title]').textContent = item.title;
    var ol = follow.querySelector('[data-help-follow-steps]'); ol.textContent = '';
    item.steps.forEach(function (step) { var li = document.createElement('li'); li.textContent = step; ol.append(li); });
    follow.hidden = false;
  }
  if (follow) {
    var toggle = follow.querySelector('[data-help-follow-toggle]');
    toggle.addEventListener('click', function () {
      var collapsed = follow.classList.toggle('is-collapsed');
      toggle.setAttribute('aria-expanded', String(!collapsed));
      toggle.textContent = collapsed ? '+' : '–';
    });
    follow.querySelector('[data-help-follow-close]').addEventListener('click', function () { follow.hidden = true; store(false, null); });
    var pending = store(true);
    if (pending && pending.steps) showFollow(pending);
  }

  goto.addEventListener('click', function () { if (current) store(false, current); });
  document.querySelectorAll('[data-help-open]').forEach(function (b) { b.addEventListener('click', open); });
  $('[data-help-close]').addEventListener('click', function () { root.close(); });
  back.addEventListener('click', showSearch);
  root.addEventListener('click', function (e) { if (e.target === root) root.close(); });
  $('[data-help-form]').addEventListener('submit', function (e) { e.preventDefault(); clearTimeout(timer); search(true); });
  input.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(function () { search(false); }, 250); });
  root.querySelectorAll('[data-help-vote]').forEach(function (b) { b.addEventListener('click', function () { vote(b.dataset.helpVote === 'yes'); }); });
  document.addEventListener('keydown', function (e) {
    if (e.key !== '?' || e.ctrlKey || e.metaKey || e.altKey) return;
    var t = e.target, tag = (t && t.tagName) || '';
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(tag) || (t && t.isContentEditable)) return;
    e.preventDefault(); open();
  });
})();

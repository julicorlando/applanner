// Repasse automático: informe o total pago e o sistema divide entre dentista e clínica pelo percentual do dentista.
(function () {
  'use strict';
  var source = document.getElementById('repasse-rules');
  if (!source) return;
  var rules = JSON.parse(source.textContent || '{}');
  function parse(v) { v = String(v || '').trim(); if (v.indexOf(',') > -1) v = v.replace(/\./g, '').replace(',', '.'); return parseFloat(v) || 0; }
  function fmt(n) { return (Math.round(n * 100) / 100).toFixed(2); }
  document.querySelectorAll('form').forEach(function (form) {
    var dentist = form.querySelector('[name=dentist_amount]'), clinic = form.querySelector('[name=clinic_amount]');
    var who = form.querySelector('select[name=professional]');
    if (!dentist || !clinic || !who || form.querySelector('[data-repasse-total]')) return;
    var box = document.createElement('label');
    box.className = 'cx-repasse';
    box.innerHTML = 'Total pago (R$) <small data-repasse-hint></small>';
    var total = document.createElement('input');
    total.type = 'text'; total.inputMode = 'decimal'; total.setAttribute('data-repasse-total', '');
    total.placeholder = 'Ex.: 80,00';
    box.appendChild(total);
    var anchor = dentist.closest('label') || dentist;
    var holder = anchor.parentElement;
    holder.parentElement.insertBefore(box, holder);
    var hint = box.querySelector('[data-repasse-hint]');
    function apply() {
      var pct = rules[who.value];
      if (pct === undefined) { hint.textContent = who.value ? '— sem percentual para este profissional; preencha os campos abaixo.' : ''; return; }
      hint.textContent = '— repasse: ' + pct + '% dentista / ' + (100 - pct) + '% clínica';
      var value = parse(total.value);
      if (!value) return;
      var part = Math.round(value * pct) / 100;
      dentist.value = fmt(part);
      clinic.value = fmt(value - part);
      dentist.dispatchEvent(new Event('input', { bubbles: true }));
    }
    total.addEventListener('input', apply);
    who.addEventListener('change', apply);
    apply();
  });
})();

(() => {
  const form = document.querySelector('[data-barber-availability]');
  if (!form) return;
  const { professional, service, starts_at: startsAt } = form.elements;
  const list = form.querySelector('[data-barber-slots]');
  const message = form.querySelector('[data-slot-message]');
  let pending;
  async function update() {
    pending?.abort();
    list.replaceChildren();
    if (!professional.value || !service.value || !startsAt.value) {
      message.textContent = 'Selecione o profissional, o serviço e a data para consultar os horários.';
      return;
    }
    const controller = new AbortController();
    pending = controller;
    const url = new URL(form.dataset.barberAvailability, location.origin);
    url.search = new URLSearchParams({
      professional_id: professional.value, service_id: service.value, date: startsAt.value.slice(0, 10),
    });
    message.textContent = 'Consultando horários disponíveis…';
    try {
      const response = await fetch(url, { signal: controller.signal, credentials: 'same-origin' });
      if (!response.ok) throw new Error('availability');
      const { slots } = await response.json();
      if (pending !== controller) return;
      message.textContent = slots.length ? 'Horários disponíveis' : 'Nenhum horário disponível nesta data.';
      for (const slot of slots) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'button';
        button.textContent = slot.label;
        const starts = slot.value.slice(0, 16);
        button.setAttribute('aria-pressed', String(startsAt.value === starts));
        button.addEventListener('click', () => {
          startsAt.value = starts;
          for (const sibling of list.children) sibling.setAttribute('aria-pressed', String(sibling === button));
        });
        list.append(button);
      }
    } catch (error) {
      if (error.name !== 'AbortError') message.textContent = 'A consulta falhou. Altere a data para tentar novamente.';
    }
  }
  for (const field of [professional, service, startsAt]) field.addEventListener('change', update);
  update();
})();

(() => {
  const form = document.querySelector('[data-queue-create]');
  if (!form) return;
  const customer = form.elements.customer;
  const fields = form.querySelector('[data-queue-new-customer]');
  const update = () => {
    const isNew = !customer.value;
    fields.hidden = !isNew;
    fields.disabled = !isNew;
    form.elements.customer_name.required = isNew;
    form.elements.customer_phone.required = isNew;
  };
  customer.addEventListener('change', update);
  update();
})();

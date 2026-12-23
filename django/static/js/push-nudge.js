/* After the app is installed, offer system notifications once. No personal data is shown here. */
(() => {
  'use strict';
  const strip = document.querySelector('[data-push-nudge]');
  if (!strip) return;
  const url = strip.dataset.pushUrl;
  const KEY = 'applanner.push-nudge.dismissed-at';
  const supported = () => window.isSecureContext && 'Notification' in window && 'PushManager' in window && 'serviceWorker' in navigator;
  const installed = () => window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
  const desktop = () => window.matchMedia('(pointer: fine)').matches && !/Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
  let dismissedAt = 0;
  try { dismissedAt = Number(localStorage.getItem(KEY) || 0); } catch (error) { /* Optional preference. */ }
  if (!supported() || Notification.permission !== 'default' || Date.now() - dismissedAt < 14 * 864e5) return;
  // Phones only receive web push from the installed app (iPhone requires it); computers can use the browser too.
  if (!installed() && !desktop()) return;
  const status = strip.querySelector('[data-push-nudge-status]');
  const button = strip.querySelector('[data-push-nudge-enable]');
  const key = value => {
    const raw = atob(value.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - value.length % 4) % 4));
    return Uint8Array.from(raw, c => c.charCodeAt(0));
  };
  let config = null;
  fetch(url, {cache: 'no-store', credentials: 'same-origin'}).then(r => r.ok ? r.json() : null).then(data => {
    config = data;
    const install = document.querySelector('[data-app-install-strip]');
    // One suggestion at a time: the install banner comes first.
    if (config && config.enabled && (!install || install.hidden)) strip.hidden = false;
  }).catch(() => {});
  strip.querySelector('[data-push-nudge-dismiss]').addEventListener('click', () => {
    strip.hidden = true;
    try { localStorage.setItem(KEY, String(Date.now())); } catch (error) { /* Optional preference. */ }
  });
  button.addEventListener('click', async () => {
    // Safari requires the permission request directly in the click, before any await.
    const permission = Notification.requestPermission();
    button.disabled = true;
    try {
      if (await permission !== 'granted') throw Error('Permissão não concedida. Você pode ativar depois em Configurações → Notificações.');
      await navigator.serviceWorker.register('/imagens/app-worker.js', {scope: '/'});
      const worker = await Promise.race([navigator.serviceWorker.ready,
        new Promise((_, reject) => setTimeout(() => reject(Error('O aplicativo ainda está atualizando. Reabra e tente novamente.')), 15000))]);
      const subscription = await worker.pushManager.getSubscription() ||
        await worker.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: key(config.publicKey)});
      const response = await fetch(url, {method: 'POST', credentials: 'same-origin',
        headers: {'Content-Type': 'application/json', 'X-CSRFToken': strip.querySelector('input[name=csrfmiddlewaretoken]').value},
        body: JSON.stringify({subscription: subscription.toJSON()})});
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw Error(data.detail || 'Não foi possível ativar neste dispositivo.');
      status.textContent = 'Pronto! Este dispositivo vai receber as notificações do ApPlanner.';
      button.hidden = true;
      setTimeout(() => { strip.hidden = true; }, 4000);
    } catch (error) {
      status.textContent = error.message || 'Não foi possível ativar neste dispositivo.';
    } finally { button.disabled = false; }
  });
})();

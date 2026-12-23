(function () {
  "use strict";
  const script = document.currentScript, START = script.dataset.start, STATUS = script.dataset.status;
  const $ = (id) => document.getElementById(id);
  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;
  let last = null, timer = null, copy = "";
  function add(tag, text, cls) { const el = document.createElement(tag); el.textContent = text; if (cls) el.className = cls; $("aia-output").append(el); }
  function fail(text) { $("aia-wait").hidden = true; $("aia-output").replaceChildren(); add("p", text, "aia-error"); }
  function line(text) {
    const title = text.match(/^\s*#*\s*\**\s*([A-Za-zÀ-ú0-9 ]{3,40}):\**\s*(.*)$/);
    if (title) { add("h3", title[1]); if (title[2]) add("p", title[2]); }
    else if (text.trim().startsWith("-")) add("p", text.replace(/^\s*-\s*/, ""), "aia-li");
    else if (text.trim()) add("p", text);
  }
  function render(run) {
    const waiting = run.status === "queued" || run.status === "running", out = run.output || "";
    $("aia-result").hidden = false; $("aia-title").textContent = run.feature; $("aia-meta").textContent = run.created;
    $("aia-facts").textContent = run.facts || ""; $("aia-wait").hidden = !waiting; $("aia-output").replaceChildren();
    if (run.status === "failed") add("p", "Não foi possível agora: " + (run.error || "tente novamente") + ".", "aia-error");
    else if (run.kind === "m-promo") out.replace(/HASHTAGS:\s*/i, "\n").split("\n").forEach((t) => t.trim() && add("p", t));
    else out.split("\n").forEach(line);
    copy = run.kind === "m-promo" ? out.replace(/HASHTAGS:\s*/i, "\n\n").trim()
      : run.kind === "m-company" ? (out.split(/\n\s*\**Mensagem:?\**:?\s*/i)[1] || "").trim().replace(/^["“]|["”]$/g, "") : out.trim();
    $("aia-actions").hidden = waiting; $("aia-copy").hidden = !copy;
    $("aia-copy").textContent = run.kind === "m-promo" ? "Copiar legenda" : run.kind === "m-company" ? "Copiar mensagem" : "Copiar resumo";
    $("aia-refresh").hidden = !last;
    clearTimeout(timer);
    if (waiting) timer = setTimeout(() => poll(run.id), 3000);
  }
  async function poll(id) {
    try {
      const answer = await fetch(STATUS.replace("/0/", "/" + id + "/"), { credentials: "same-origin" });
      if (!answer.ok) throw new Error();
      render(await answer.json());
    } catch (error) { fail("A conexão falhou. A análise continua e aparecerá em Últimas análises."); }
  }
  async function start(feature, refresh) {
    last = feature; clearTimeout(timer);
    const body = new FormData(); body.append("feature", feature); if (refresh) body.append("refresh", "1");
    body.append("company", $("aia-company").value); body.append("topic", $("aia-topic").value);
    body.append("audience", $("aia-audience").value); body.append("post_type", $("aia-post-type").value);
    $("aia-result").hidden = false; $("aia-output").replaceChildren(); $("aia-wait").hidden = false; $("aia-actions").hidden = true;
    $("aia-result").scrollIntoView({ block: "nearest" });
    try {
      const answer = await fetch(START, { method: "POST", body, credentials: "same-origin", headers: { "X-CSRFToken": csrf } });
      const data = await answer.json();
      if (answer.ok) render(data); else fail(data.error || "Não foi possível iniciar.");
    } catch (error) { fail("A conexão falhou. Tente de novo."); }
  }
  document.querySelectorAll("[data-run]").forEach((b) => b.addEventListener("click", () => start(b.dataset.run)));
  document.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", () => { last = null; poll(b.dataset.open); }));
  $("aia-refresh").addEventListener("click", () => last && start(last, true));
  $("aia-copy").addEventListener("click", async (event) => {
    const button = event.currentTarget, text = button.textContent;
    try { await navigator.clipboard.writeText(copy); button.textContent = "Copiado"; setTimeout(() => { button.textContent = text; }, 1500); }
    catch (error) { window.prompt("Copie o texto:", copy); }
  });
})();

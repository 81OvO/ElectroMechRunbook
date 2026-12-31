"use strict";
function simulate(pricing, count, yieldPct) {
  const need = Math.ceil(count * 100 / yieldPct);
  let unit = 0, spend = 0;
  for (const [qty, price, min, pack, stock] of pricing.items) {
    const gap = Math.max(0, qty * need - stock);
    const buy = gap ? Math.ceil(Math.max(gap, min) / pack) * pack : 0;
    unit += qty * price;
    spend += buy * price;
  }
  const batches = Math.ceil(need / pricing.boards);
  return {need, unit, effective: Math.round(unit * need / count),
          first: spend + batches * pricing.boardFee + pricing.fixed + need * pricing.assembly};
}
function connect(doc) {
  const all = s => doc.querySelectorAll(s);
  const one = s => doc.querySelector(s);
  const listen = (selector, event, fn) => {
    for (const element of all(selector)) element.addEventListener(event, () => fn(element));
  };
  function mode(selected) {
    for (const button of all("[data-mode]"))
      button.setAttribute("aria-pressed", String(button.dataset.mode === selected));
    for (const group of all("[data-version]"))
      group.classList.toggle("off", selected !== "both" && group.dataset.version !== "both" &&
        group.dataset.version !== selected);
    if (one("#spot")) one("#spot").value = "all";
    for (const node of all("[data-point]")) node.classList.toggle("off", false);
  }
  const modes = all("[data-mode]");
  if (modes.length) mode(modes[modes.length - 1].dataset.mode);
  listen("[data-mode]", "click", el => mode(el.dataset.mode));
  listen("[data-switch]", "change", el => {
    for (const node of all("[data-layer]"))
      if (node.dataset.layer === el.dataset.switch) node.classList.toggle("off", !el.checked);
  });
  listen("[data-side]", "click", el => {
    for (const button of all("[data-side]"))
      button.setAttribute("aria-pressed", String(button.dataset.side === el.dataset.side));
    for (const group of all("[data-face]"))
      group.classList.toggle("off", group.dataset.face !== el.dataset.side);
  });
  listen("[data-bottom]", "change", el => {
    for (const node of all("[data-layer]"))
      if (node.dataset.layer === el.dataset.bottom) node.classList.toggle("off", !el.checked);
  });
  listen("[data-ref-toggle]", "change", el => {
    for (const ref of all("[data-bottom-ref]")) ref.classList.toggle("off", !el.checked);
  });
  listen("#spot", "change", el => {
    for (const node of all("[data-point]"))
      node.classList.toggle("off", el.value !== "all" && node.dataset.point !== el.value);
  });
  listen("[data-filter]", "change", el => {
    for (const row of all("[data-level]"))
      if (row.dataset.level === el.dataset.filter) row.hidden = !el.checked;
  });
  const price = one("#pricing");
  if (price) {
    const model = JSON.parse(price.dataset.model);
    const money = n => "¥" + (n / 100).toFixed(2);
    function update() {
      const count = Number(one("#count").value);
      const rate = Number(one("#yield").value);
      const result = simulate(model, count, rate);
      one("#countLabel").textContent = count + " 套";
      one("#yieldLabel").textContent = rate + "%";
      one("#need").textContent = result.need + " 套";
      one("#net").textContent = money(result.unit);
      one("#effective").textContent = money(result.effective);
      one("#first").textContent = money(result.first);
    }
    listen("#pricing input", "input", update);
    update();
  }
}
connect(document);

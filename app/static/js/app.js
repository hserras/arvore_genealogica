function normalize(text) {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

document.querySelectorAll("form.js-confirm").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(form.dataset.confirm)) {
      event.preventDefault();
    }
  });
});

// Transforma <select class="js-picker"> numa caixa de pesquisa (sem acentos); sem JS continua a ser um select.
document.querySelectorAll("select.js-picker").forEach((select) => {
  const options = Array.from(select.options).filter((option) => option.value !== "");
  const required = select.required;
  const wrap = document.createElement("div");
  wrap.className = "picker";
  const input = document.createElement("input");
  input.type = "search";
  input.autocomplete = "off";
  input.placeholder = select.dataset.placeholder || "";
  const list = document.createElement("ul");
  list.className = "picker-results";
  list.hidden = true;

  const chosen = options.find((option) => option.value === select.value);
  input.value = chosen ? chosen.textContent : "";
  select.required = false;
  select.hidden = true;
  wrap.append(input, list);
  select.after(wrap);

  const choose = (option) => {
    select.value = option.value;
    input.value = option.textContent;
    input.setCustomValidity("");
    list.hidden = true;
  };

  const show = () => {
    const terms = normalize(input.value).split(/\s+/).filter(Boolean);
    list.replaceChildren();
    if (terms.length === 0) {
      list.hidden = true;
      return;
    }
    const matches = options.filter((option) => {
      const text = normalize(option.textContent);
      return terms.every((term) => text.includes(term));
    });
    matches.slice(0, 20).forEach((option) => {
      const item = document.createElement("li");
      item.textContent = option.textContent;
      item.addEventListener("mousedown", (event) => {
        event.preventDefault();
        choose(option);
      });
      list.append(item);
    });
    list.hidden = matches.length === 0;
  };

  input.addEventListener("input", () => {
    select.value = "";
    input.setCustomValidity("");
    show();
  });
  input.addEventListener("focus", () => {
    if (!select.value) show();
  });
  input.addEventListener("blur", () => {
    list.hidden = true;
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !list.hidden && list.firstChild) {
      event.preventDefault();
      const first = options.find((option) => option.textContent === list.firstChild.textContent);
      if (first) choose(first);
    } else if (event.key === "Escape") {
      list.hidden = true;
    }
  });
  if (select.form) {
    select.form.addEventListener("submit", (event) => {
      if (required && !select.value) {
        event.preventDefault();
        input.setCustomValidity(select.dataset.requiredMsg || "");
        input.reportValidity();
      }
    });
  }
});

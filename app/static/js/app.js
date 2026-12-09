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

// Painel lateral das árvores: clicar numa pessoa mostra (e permite editar) os dados sem sair da árvore.
const treeLayout = document.querySelector("[data-tree-layout]");
if (treeLayout) {
  const panel = treeLayout.querySelector("#side-panel");
  const body = panel.querySelector(".side-panel-body");
  let selectedId = null;

  const markSelected = () => {
    treeLayout.querySelectorAll("svg.tree g.selected").forEach((g) => g.classList.remove("selected"));
    if (selectedId === null) return;
    const link = treeLayout.querySelector(`svg.tree a[data-person="${selectedId}"]`);
    if (link) link.querySelector("g").classList.add("selected");
  };

  const closePanel = () => {
    panel.hidden = true;
    selectedId = null;
    markSelected();
  };

  const showFragment = (html, id) => {
    body.innerHTML = html;
    panel.hidden = false;
    selectedId = id;
    markSelected();
  };

  const showError = () => {
    body.textContent = panel.dataset.error || "";
    panel.hidden = false;
  };

  // Pedidos ao servidor; se a sessão expirou, vai para o login em vez de injetar a página de login no painel.
  const request = async (url, options = {}) => {
    const response = await fetch(url, { credentials: "same-origin", ...options });
    if (response.redirected && new URL(response.url).pathname === "/login") {
      window.location.href = response.url;
      return null;
    }
    return response;
  };

  const openPerson = async (id, edit = false) => {
    try {
      const response = await request(`/people/${id}/panel${edit ? "?edit=1" : ""}`);
      if (!response) return;
      if (!response.ok) return showError();
      showFragment(await response.text(), id);
    } catch {
      showError();
    }
  };

  const refreshTree = async () => {
    const response = await request(window.location.href);
    if (!response || !response.ok) return;
    const doc = new DOMParser().parseFromString(await response.text(), "text/html");
    const fresh = doc.querySelector("[data-tree-layout] .tree-wrap");
    const current = treeLayout.querySelector(".tree-wrap");
    if (!fresh || !current) return;
    const { scrollLeft, scrollTop } = current;
    current.innerHTML = fresh.innerHTML;
    current.scrollLeft = scrollLeft;
    current.scrollTop = scrollTop;
    markSelected();
  };

  const plainClick = (event) =>
    event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey;

  // Centra a vista: na pessoa indicada; senão na pessoa-raiz (árvore de uma pessoa) ou no meio da árvore.
  const centerView = (personId = null) => {
    const wrap = treeLayout.querySelector(".tree-wrap");
    const svg = wrap && wrap.querySelector("svg.tree");
    if (!svg) return;
    const target =
      (personId !== null && svg.querySelector(`a[data-person="${personId}"]`)) ||
      (svg.querySelector("g.root") && svg.querySelector("g.root").closest("a"));
    const wrapBox = wrap.getBoundingClientRect();
    const box = (target || svg).getBoundingClientRect();
    const x = box.left - wrapBox.left + wrap.scrollLeft + box.width / 2;
    wrap.scrollLeft = x - wrap.clientWidth / 2;
    if (target) {
      const y = box.top - wrapBox.top + wrap.scrollTop + box.height / 2;
      wrap.scrollTop = y - wrap.clientHeight / 2;
    }
  };

  centerView();

  treeLayout.addEventListener("click", (event) => {
    const box = event.target.closest("svg.tree a[data-person]");
    if (box && plainClick(event)) {
      event.preventDefault();
      openPerson(box.dataset.person);
      return;
    }
    const relative = event.target.closest("#side-panel [data-person-link]");
    if (relative && plainClick(event)) {
      event.preventDefault();
      openPerson(relative.dataset.personLink);
      return;
    }
    if (event.target.closest("[data-panel-close]")) {
      closePanel();
    } else if (event.target.closest("[data-tree-center]")) {
      centerView(selectedId);
    } else if (event.target.closest("[data-panel-edit], [data-panel-cancel]")) {
      const editing = Boolean(event.target.closest("[data-panel-edit]"));
      body.querySelector("[data-panel-view]").hidden = editing;
      body.querySelector("[data-panel-form]").hidden = !editing;
    }
  });

  treeLayout.addEventListener("submit", async (event) => {
    const form = event.target.closest("form[data-panel-form]");
    if (!form) return;
    event.preventDefault();
    try {
      const response = await request(form.action, { method: "POST", body: new FormData(form) });
      if (!response) return;
      // 200 = guardado, 400 = erro de validação (o fragmento traz a mensagem); outros códigos são falhas
      if (response.status !== 200 && response.status !== 400) return showError();
      showFragment(await response.text(), selectedId);
      if (response.ok) await refreshTree();
    } catch {
      showError();
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !panel.hidden && !event.target.closest("input, select, textarea")) {
      closePanel();
    }
  });
}

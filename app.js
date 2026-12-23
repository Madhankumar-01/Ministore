const view = document.getElementById("view");
const nav = document.getElementById("nav");
const msg = document.getElementById("msg");
let user = null;

async function api(path, method = "GET", data) {
  const res = await fetch("/api" + path, {
    method,
    headers: { "Content-Type": "application/json", "X-Requested-With": "store" },
    body: data && JSON.stringify(data),
  });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(json.error || "Request failed");
  return json;
}

// Build elements with textContent, so user data is never treated as HTML
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(c => c !== null && c !== false));
  return node;
}
const rupees = p => "₹" + (p / 100).toLocaleString("en-IN", { minimumFractionDigits: 2 });
const say = text => { msg.textContent = text; msg.hidden = !text; };
const run = fn => async e => {
  e?.preventDefault();
  say("");
  try { await fn(e); } catch (err) { say(err.message); }
};
const button = (label, fn, props = {}) => el("button", { type: "button", onclick: run(fn), ...props }, label);
const field = (label, name, props = {}) =>
  el("label", {}, label, el(props.rows ? "textarea" : "input", { name, ...props }));
const values = form => Object.fromEntries(new FormData(form));

function drawNav() {
  nav.replaceChildren(
    el("a", { href: "#shop" }, "Shop"),
    ...(user ? [
      el("a", { href: "#cart" }, "Cart"),
      el("a", { href: "#orders" }, "My orders"),
      user.role === "admin" ? el("a", { href: "#admin" }, "Admin") : "",
      button("Log out", async () => { await api("/logout", "POST"); user = null; go("shop"); }, { className: "alt" }),
    ] : [el("a", { href: "#login" }, "Log in")]),
  );
}

async function shopView() {
  const grid = el("div", { className: "grid" });
  let latest = 0;
  async function load(q = "") {
    const id = ++latest;
    const products = await api("/products?q=" + encodeURIComponent(q));
    if (id !== latest) return;
    grid.replaceChildren(...products.map(p => el("div", { className: "card" },
      p.image_url ? el("img", { src: p.image_url, alt: p.name }) : null,
      el("h3", {}, p.name),
      el("p", { className: "muted" }, p.description),
      el("p", { className: "price" }, rupees(p.price_paise)),
      el("p", { className: "muted" }, p.stock ? `${p.stock} in stock` : "Out of stock"),
      button("Add to cart", async () => {
        if (!user) return go("login");
        const cart = await api("/cart");
        const have = cart.items.find(i => i.product_id === p.id)?.quantity || 0;
        await api(`/cart/${p.id}`, "PUT", { quantity: have + 1 });
        say(`${p.name} added to cart`);
      }, { disabled: !p.stock }),
    )));
    if (!products.length) grid.append(el("p", {}, "No products found."));
  }
  await load();
  return [el("input", { placeholder: "Search products", oninput: run(e => load(e.target.value)) }), grid];
}

function loginView() {
  const submit = path => run(async e => {
    user = await api(path, "POST", values(e.target));
    go("shop");
  });
  return [
    el("form", { className: "card", onsubmit: submit("/login") },
      el("h2", {}, "Log in"),
      field("Email", "email", { type: "email", required: true }),
      field("Password", "password", { type: "password", required: true }),
      el("button", {}, "Log in")),
    el("form", { className: "card", onsubmit: submit("/register") },
      el("h2", {}, "New here? Register"),
      field("Name", "name", { required: true }),
      field("Email", "email", { type: "email", required: true }),
      field("Password (8+ characters)", "password", { type: "password", minLength: 8, required: true }),
      el("button", {}, "Create account")),
  ];
}

async function cartView() {
  const cart = await api("/cart");
  if (!cart.items.length) return [el("h2", {}, "Your cart is empty")];
  const setQty = (id, quantity) => async () => { await api(`/cart/${id}`, "PUT", { quantity }); await render(); };
  return [
    el("h2", {}, "Your cart"),
    ...cart.items.map(i => el("div", { className: "card row" },
      el("div", {}, el("b", {}, i.name), el("div", { className: "muted" }, `${rupees(i.price_paise)} × ${i.quantity}`)),
      el("div", { className: "row" },
        button("−", setQty(i.product_id, i.quantity - 1), { className: "alt" }),
        button("+", setQty(i.product_id, i.quantity + 1), { className: "alt" }),
        button("Remove", setQty(i.product_id, 0), { className: "alt" })))),
    el("form", { className: "card", onsubmit: run(async e => {
      const order = await api("/orders", "POST", values(e.target));
      go("orders");
      say(`Order #${order.id} placed`);
    }) },
      el("p", { className: "price" }, "Total: " + rupees(cart.total_paise)),
      field("Full name", "name", { value: user.name, required: true }),
      field("Phone", "phone", { type: "tel", required: true }),
      field("Delivery address", "address", { rows: 3, required: true }),
      el("p", { className: "muted" }, "Payment: cash on delivery"),
      el("button", {}, "Place order")),
  ];
}

function orderCard(o, actions) {
  return el("div", { className: "card" },
    el("div", { className: "row" }, el("b", {}, `Order #${o.id}`), el("b", {}, o.status.toUpperCase())),
    el("ul", {}, ...o.items.map(i => el("li", {}, `${i.name} × ${i.quantity} (${rupees(i.price_paise)} each)`))),
    el("p", { className: "price" }, rupees(o.total_paise)),
    el("p", { className: "muted" }, `To: ${o.ship_name}, ${o.phone}, ${o.address}`),
    el("p", { className: "muted" }, o.history.map(h => `${h.status}: ${new Date(h.created_at).toLocaleString()}`).join(" → ")),
    el("div", { className: "row" }, ...actions));
}

async function ordersView() {
  const orders = await api("/orders");
  return [el("h2", {}, "My orders"), ...orders.map(o => orderCard(o, o.status === "placed" ? [
    button("Cancel order", async () => { await api(`/orders/${o.id}/cancel`, "POST"); await render(); }, { className: "alt" }),
  ] : [])), orders.length ? "" : el("p", {}, "No orders yet.")];
}

async function adminView() {
  if (user.role !== "admin") return [el("p", {}, "Admins only.")];
  const [products, orders] = await Promise.all([api("/products"), api("/admin/orders")]);
  let editing = null;
  const title = el("h2", {}, "Add product");
  const form = el("form", { className: "card", onsubmit: run(async () => {
    const d = values(form);
    d.price_paise = Math.round(Number(d.price) * 100);
    d.stock = Number(d.stock);
    delete d.price;
    await api(editing ? `/products/${editing}` : "/products", editing ? "PUT" : "POST", d);
    await render();
    say("Product saved");
  }) },
    title,
    field("Name", "name", { required: true }),
    field("Description", "description", { rows: 2 }),
    field("Price (₹)", "price", { type: "number", min: "0.01", step: "0.01", required: true }),
    field("Stock", "stock", { type: "number", min: "0", step: "1", required: true }),
    field("Image URL (optional)", "image_url", { type: "url" }),
    el("button", {}, "Save product"), " ",
    button("Clear", () => render(), { className: "alt" }));
  const edit = p => () => {
    editing = p.id;
    title.textContent = "Edit " + p.name;
    for (const key of ["name", "description", "stock", "image_url"]) form.elements[key].value = p[key];
    form.elements.price.value = p.price_paise / 100;
    form.scrollIntoView();
  };
  return [
    form,
    el("h2", {}, "Products"),
    ...products.map(p => el("div", { className: "card row" },
      el("div", {}, el("b", {}, p.name), el("div", { className: "muted" }, `${rupees(p.price_paise)} · stock ${p.stock}`)),
      el("div", { className: "row" },
        button("Edit", edit(p), { className: "alt" }),
        button("Delete", async () => {
          if (confirm(`Delete ${p.name}?`)) { await api(`/products/${p.id}`, "DELETE"); await render(); }
        }, { className: "alt" })))),
    el("h2", {}, "All orders"),
    ...orders.map(o => orderCard(o, o.next_statuses.map(status =>
      button("Mark " + status, async () => { await api(`/orders/${o.id}/status`, "PATCH", { status }); await render(); })))),
  ];
}

const views = { shop: shopView, login: loginView, cart: cartView, orders: ordersView, admin: adminView };
let renderId = 0;
async function render() {
  const id = ++renderId;
  let name = location.hash.slice(1) || "shop";
  if (!views[name]) name = "shop";
  if (!user && name !== "shop") name = "login";
  drawNav();
  try {
    const nodes = await views[name]();
    if (id === renderId) view.replaceChildren(...nodes);
  } catch (err) { say(err.message); }
}
function go(name) {
  if (location.hash === "#" + name) render();
  else location.hash = name;
}
window.addEventListener("hashchange", () => { say(""); render(); });
(async () => { user = (await api("/me")).user; render(); })().catch(err => say(err.message));

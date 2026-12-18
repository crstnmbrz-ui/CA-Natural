// Static hosting renders the product cards without the Django template context.
// Only the server-provided catalog can initiate a checkout.
function storefrontCatalog() {
  const products = {};
  for (const card of document.querySelectorAll(".product-card[data-sku]")) {
    products[card.dataset.sku] = {
      name: card.querySelector("h3").textContent.trim(),
      unit_amount: Math.round(Number(card.querySelector(".price").textContent.replace("$", "")) * 100),
      image: card.querySelector("img").src
    };
  }
  for (const option of document.querySelectorAll("#soapSize option")) {
    const size = option.textContent.split(" - ")[0].trim();
    products["soap-" + size.toLowerCase()] = {
      name: "CA Natural Soap - " + size,
      unit_amount: Number(option.value) * 100,
      image: document.querySelector(".product-card.soap img").src
    };
  }
  return products;
}

const serverCatalog = document.getElementById("checkoutCatalog");
const catalog = serverCatalog ? JSON.parse(serverCatalog.textContent) : storefrontCatalog();
const cartKey = "ca-natural-cart-v1";
const attemptKey = "ca-natural-checkout-attempt";
let cart = [];
let checkoutBusy = false;
try {
  const saved = JSON.parse(localStorage.getItem(cartKey) || "[]");
  if (Array.isArray(saved)) {
    const seen = new Set();
    cart = saved.filter(item => {
      if (!item || !Object.hasOwn(catalog, item.sku) || seen.has(item.sku) ||
          !Number.isInteger(item.quantity) || item.quantity < 1 || item.quantity > 20) return false;
      seen.add(item.sku);
      return true;
    }).map(({sku, quantity}) => ({sku, quantity}));
  }
} catch (_) { /* Cart still works when browser storage is unavailable. */ }

const money = cents => new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"}).format(cents / 100);
let memoryAttempt = null;

function saveCart() {
  memoryAttempt = null;
  try {
    localStorage.setItem(cartKey, JSON.stringify(cart));
    sessionStorage.removeItem(attemptKey);
  } catch (_) {}
}

function addToCart(sku) {
  if (checkoutBusy || !Object.hasOwn(catalog, sku)) return;
  const existing = cart.find(item => item.sku === sku);
  if (existing) existing.quantity = Math.min(20, existing.quantity + 1);
  else cart.push({sku, quantity: 1});
  saveCart();
  renderCart();
}

function addSoapToCart() {
  addToCart(document.getElementById("soapSize").value === "8" ? "soap-small" : "soap-large");
}

function changeQuantity(sku, amount) {
  if (checkoutBusy) return;
  const item = cart.find(row => row.sku === sku);
  if (!item) return;
  item.quantity = Math.min(20, item.quantity + amount);
  cart = cart.filter(row => row.quantity > 0);
  saveCart();
  renderCart();
}

function renderCart() {
  const container = document.getElementById("cartItems");
  container.replaceChildren();
  let total = 0, count = 0;
  if (!cart.length) {
    const empty = document.createElement("p");
    empty.className = "empty-cart";
    empty.textContent = "Your cart is empty.";
    container.append(empty);
  }
  for (const item of cart) {
    const product = catalog[item.sku];
    const row = document.createElement("div");
    row.className = "cart-item";
    const img = document.createElement("img");
    img.src = product.image;
    img.alt = product.name;
    const info = document.createElement("div");
    info.className = "cart-item-info";
    const title = document.createElement("h3");
    title.textContent = product.name;
    const price = document.createElement("p");
    price.textContent = money(product.unit_amount * item.quantity);
    const controls = document.createElement("div");
    controls.className = "quantity-controls";
    const quantity = document.createElement("span");
    quantity.textContent = item.quantity;
    const button = (text, label, handler) => {
      const element = document.createElement("button");
      element.type = "button";
      element.textContent = text;
      element.setAttribute("aria-label", label);
      element.disabled = checkoutBusy;
      element.addEventListener("click", handler);
      return element;
    };
    controls.append(button("−", `Remove one ${product.name}`, () => changeQuantity(item.sku, -1)),
                    quantity, button("+", `Add one ${product.name}`, () => changeQuantity(item.sku, 1)));
    info.append(title, price, controls);
    const remove = button("×", `Remove ${product.name}`, () => changeQuantity(item.sku, -item.quantity));
    remove.className = "remove-cart-item";
    row.append(img, info, remove);
    container.append(row);
    total += product.unit_amount * item.quantity;
    count += item.quantity;
  }
  document.querySelector(".cart-count").textContent = count;
  document.getElementById("cartTotal").textContent = money(total);
  document.getElementById("checkoutButton").disabled = !serverCatalog || !cart.length || checkoutBusy;
  if (!serverCatalog) {
    document.getElementById("checkoutMessage").textContent =
      cart.length ? "Online checkout is not available yet." : "";
  }
}

function openCart() { document.getElementById("cartPanel").classList.add("open"); }
function closeCart() { document.getElementById("cartPanel").classList.remove("open"); }

async function startCheckout() {
  if (!serverCatalog || !cart.length || checkoutBusy) return;
  checkoutBusy = true;
  const message = document.getElementById("checkoutMessage");
  const button = document.getElementById("checkoutButton");
  message.textContent = "Opening secure checkout…";
  button.textContent = "Please wait…";
  renderCart();
  try {
    const fingerprint = JSON.stringify(cart);
    let attempt = memoryAttempt;
    try { attempt = JSON.parse(sessionStorage.getItem(attemptKey)) || attempt; } catch (_) {}
    if (!attempt || attempt.fingerprint !== fingerprint) {
      attempt = {id: crypto.randomUUID(), fingerprint};
      memoryAttempt = attempt;
      try { sessionStorage.setItem(attemptKey, JSON.stringify(attempt)); } catch (_) {}
    }
    const response = await fetch("/api/checkout/", {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-CSRFToken": document.getElementById("checkoutCsrf").value},
      body: JSON.stringify({items: cart, attempt_id: attempt.id})
    });
    const result = await response.json();
    if (!response.ok) {
      if (response.status === 409) {
        memoryAttempt = null;
        try { sessionStorage.removeItem(attemptKey); } catch (_) {}
      }
      throw new Error(result.error || "Checkout could not be opened. Please retry.");
    }
    window.location.assign(result.url);
  } catch (error) {
    message.textContent = error.message || "Connection failed. Please try again.";
    checkoutBusy = false;
    button.textContent = "Checkout";
    renderCart();
  }
}

if (new URLSearchParams(location.search).get("checkout") === "cancelled") {
  // Returning from Stripe does not mark an order paid or discard the cart.
  document.getElementById("checkoutMessage").textContent = "Checkout was cancelled. Your cart is still here.";
  openCart();
}
renderCart();

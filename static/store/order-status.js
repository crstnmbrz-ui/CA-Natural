(() => {
  const state = document.getElementById("orderStatus");
  const purchased = JSON.parse(document.getElementById("purchasedItems").textContent);
  const normalized = rows => JSON.stringify(rows.map(({sku, quantity}) => ({sku, quantity})).sort((a, b) => a.sku.localeCompare(b.sku)));
  function paid() {
    document.getElementById("statusTitle").textContent = "Thank you for your order.";
    document.getElementById("statusMessage").textContent = "Your payment is confirmed. We will prepare your order.";
    try {
      const cart = JSON.parse(localStorage.getItem("ca-natural-cart-v1") || "[]");
      // Preserve carts that were changed in another tab during checkout.
      if (normalized(cart) === normalized(purchased)) localStorage.removeItem("ca-natural-cart-v1");
      sessionStorage.removeItem("ca-natural-checkout-attempt");
    } catch (_) {}
  }
  let attempts = 0;
  async function poll() {
    try {
      const response = await fetch("/api/checkout/status/" + location.search);
      if (!response.ok) return;
      const result = await response.json();
      if (result.status === "paid") { paid(); return; }
      if (result.status === "failed" || result.status === "expired") {
        document.getElementById("statusTitle").textContent = "Checkout was not completed.";
        document.getElementById("statusMessage").textContent = "Your order has not been marked paid. Return to your cart to try again.";
        return;
      }
    } catch (_) { /* Keep honest pending state when connectivity is lost. */ }
    if (++attempts < 20) setTimeout(poll, 3000);
  }
  if (state.dataset.status === "paid") paid();
  else poll();
})();

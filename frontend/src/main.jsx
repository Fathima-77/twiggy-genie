import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

const API = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/$/, "");

async function request(path, { token, ...options } = {}) {
  const response = await fetch(`${API}${path}`, {
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers,
    },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail;
    throw new Error(typeof detail === "string" ? detail : detail?.message || "Request failed");
  }
  return body;
}

function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem("twiggy-token") || "");
  const [profile, setProfile] = useState({ city: "Bengaluru", diet: "veg", budget: 500, allergens: "" });
  const [restaurants, setRestaurants] = useState([]);
  const [restaurant, setRestaurant] = useState(null);
  const [menu, setMenu] = useState([]);
  const [cart, setCart] = useState({ items: [], total: 0 });
  const [preview, setPreview] = useState(null);
  const [order, setOrder] = useState(null);
  const [chatInput, setChatInput] = useState("");
  const [chat, setChat] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");

  async function loadRestaurants(city = profile.city) {
    const result = await request(`/api/restaurants?city=${encodeURIComponent(city)}&is_open=true`);
    setRestaurants(result.restaurants);
  }

  async function loadCart(currentToken = token) {
    if (currentToken) setCart(await request("/api/cart/me", { token: currentToken }));
  }

  useEffect(() => {
    loadRestaurants().catch((reason) => setError(reason.message));
  }, []);

  useEffect(() => {
    if (!token) return;
    request("/api/auth/me", { token })
      .then((data) => setProfile((current) => ({ ...current, ...data })))
      .then(() => loadCart(token))
      .catch((reason) => {
        sessionStorage.removeItem("twiggy-token");
        setToken("");
        setError(reason.message);
      });
  }, [token]);

  async function createProfile(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await request("/api/eval/token", {
        method: "POST",
        body: JSON.stringify({
          city: profile.city,
          diet: profile.diet,
          budget: Number(profile.budget),
          allergens: profile.allergens.split(",").map((item) => item.trim()).filter(Boolean),
        }),
      });
      sessionStorage.setItem("twiggy-token", result.token);
      setToken(result.token);
      await loadRestaurants(profile.city);
    } catch (reason) {
      setError(reason.message);
    } finally {
      setBusy(false);
    }
  }

  async function openRestaurant(item) {
    setError("");
    try {
      const result = await request(`/api/restaurants/${item.id}/menu`);
      setRestaurant(result.restaurant);
      setMenu(result.menu);
    } catch (reason) {
      setError(reason.message);
    }
  }

  async function addDish(dish) {
    setBusy(true);
    setError("");
    try {
      await request("/api/cart/add", {
        token,
        method: "POST",
        body: JSON.stringify({ dish_id: dish.id, quantity: 1 }),
      });
      await loadCart();
    } catch (reason) {
      setError(reason.message);
    } finally {
      setBusy(false);
    }
  }

  async function previewOrder() {
    setBusy(true);
    setError("");
    try {
      setPreview(await request("/api/orders/preview", { token, method: "POST" }));
    } catch (reason) {
      setError(reason.message);
    } finally {
      setBusy(false);
    }
  }

  async function placeOrder(confirmHighValue = false) {
    if (!preview) return;
    setBusy(true);
    setError("");
    try {
      const placed = await request("/api/orders/place", {
        token,
        method: "POST",
        body: JSON.stringify({
          confirmation_id: preview.confirmation_id,
          confirm_high_value: confirmHighValue,
        }),
      });
      setOrder(placed);
      setPreview(null);
      await loadCart();
    } catch (reason) {
      setError(reason.message);
    } finally {
      setBusy(false);
    }
  }

  async function sendChat(event) {
    event.preventDefault();
    if (!chatInput.trim() || !token) return;
    const message = chatInput.trim();
    setChat((items) => [...items, { from: "you", text: message }]);
    setChatInput("");
    setBusy(true);
    setError("");
    try {
      const response = await request("/mcp", {
        token,
        method: "POST",
        headers: { Accept: "application/json, text/event-stream" },
        body: JSON.stringify({
          jsonrpc: "2.0",
          id: Date.now(),
          method: "tools/call",
          params: { name: "genie_chat", arguments: { message } },
        }),
      });
      const result = response.result;
      if (result?.isError) {
        throw new Error(result.content?.[0]?.text || "Genie could not process that request");
      }
      const reply = result.structuredContent;
      setChat((items) => [...items, { from: "genie", text: reply.message, data: reply }]);
      if (reply.action === "order_placed") {
        setOrder(reply.order);
        await loadCart();
      }
      if (reply.action === "confirmation_required") setPreview(reply.preview);
    } catch (reason) {
      setError(reason.message);
    } finally {
      setBusy(false);
    }
  }

  async function trackOrder() {
    if (!order?.order_id) return;
    try {
      const result = await request(`/api/orders/${order.order_id}/track`, { token });
      setOrder(result);
    } catch (reason) {
      setError(reason.message);
    }
  }

  async function cancelOrder() {
    if (!order?.order_id) return;
    setBusy(true);
    try {
      const result = await request(`/api/orders/${order.order_id}/cancel`, {
        token,
        method: "POST",
      });
      setOrder((current) => ({ ...current, ...result }));
    } catch (reason) {
      setError(reason.message);
    } finally {
      setBusy(false);
    }
  }

  const visibleRestaurants = restaurants.filter((item) =>
    `${item.name} ${item.cuisine}`.toLowerCase().includes(query.toLowerCase()),
  );

  return (
    <main className="shell">
      <header className="topbar">
        <a className="brand" href="#"><span className="brand-mark">t.</span><span>Twiggy<span className="brand-light">Genie</span><small>GOOD FOOD, GOOD FEELING</small></span></a>
        <div className="header-right"><span className="open-indicator" /> Serving {profile.city}<span className="header-sparkle">✳</span></div>
      </header>

      <section className="hero">
        <div className="hero-copy">
          <span className="eyebrow">YOUR THOUGHTFUL FOOD COMPANION</span>
          <h1>A little magic.<br /><em>A lot of good food.</em></h1>
          <p>Tell Genie what sounds good. We’ll find something delicious that fits you.</p>
          <a className="hero-link" href="#genie">Meet your Genie <span>↓</span></a>
        </div>
        <div className="hero-art" aria-hidden="true"><div className="sun-disc" /><div className="leaf leaf-one" /><div className="leaf leaf-two" /><div className="plate"><div className="plate-food">✳</div></div><span className="art-sparkle">✦</span><span className="art-dot" /></div>
        <div className="hero-caption">MADE FOR YOUR KIND OF CRAVING <span>✳</span></div>
      </section>

      <section className="benefits">
        <div><span className="benefit-icon">✳</span><span><b>Made for you</b><small>Your diet, your rules.</small></span></div>
        <div><span className="benefit-icon">⌂</span><span><b>Local favourites</b><small>Good food around the corner.</small></span></div>
        <div><span className="benefit-icon">♡</span><span><b>Thoughtful choices</b><small>Every order, your call.</small></span></div>
      </section>

      <section className="workspace">
        <div className="main-column">
          <div className="section-heading"><div><span className="eyebrow">A GOOD PLACE TO START</span><h2>Find your next favourite</h2></div><span className="heading-flower">✳</span></div>
          {!token ? (
            <form className="profile-card" onSubmit={createProfile}>
              <h3>First, let’s make it yours</h3>
              <p>Set your food preferences to get started.</p>
              <div className="form-grid">
                <label>City<select value={profile.city} onChange={(e) => setProfile({ ...profile, city: e.target.value })}>{["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"].map((city) => <option key={city}>{city}</option>)}</select></label>
                <label>Diet<select value={profile.diet} onChange={(e) => setProfile({ ...profile, diet: e.target.value })}>{["veg", "jain", "eggetarian", "nonveg"].map((diet) => <option key={diet} value={diet}>{diet[0].toUpperCase() + diet.slice(1)}</option>)}</select></label>
                <label>Budget (₹)<input type="number" min="1" value={profile.budget} onChange={(e) => setProfile({ ...profile, budget: e.target.value })} /></label>
                <label>Allergens <input placeholder="e.g. peanuts, dairy" value={profile.allergens} onChange={(e) => setProfile({ ...profile, allergens: e.target.value })} /></label>
              </div>
              <button className="button-primary" disabled={busy}>{busy ? "Getting things ready…" : "Get started"} <span>→</span></button>
              <small className="form-note">Your diet and allergens are checked before items can be added.</small>
            </form>
          ) : (
            <>
              <div className="search-row"><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search restaurants or cuisine" /><button className="button-outline" onClick={() => loadRestaurants()}>Refresh</button></div>
              <div className="restaurant-grid">
                {visibleRestaurants.slice(0, 12).map((item, index) => <button className={`restaurant-card tone-${index % 4} ${restaurant?.id === item.id ? "selected" : ""}`} key={item.id} onClick={() => openRestaurant(item)}>
                  <span className="restaurant-art">{["◒", "✳", "❋", "◉"][index % 4]}</span><span className="restaurant-name">{item.name}</span><span className="restaurant-meta">{item.cuisine || "Local favourites"} <span>★ {item.rating ?? "—"}</span></span><span className="restaurant-city">{item.city}</span>
                </button>)}
              </div>
              {restaurant && <div className="menu-panel"><div className="section-heading compact"><div><span className="eyebrow">{restaurant.cuisine}</span><h3>{restaurant.name} menu</h3></div><button className="icon-button" onClick={() => setRestaurant(null)} aria-label="Close menu">×</button></div>
                <div className="menu-list">{menu.map((dish) => <div className="menu-item" key={dish.id}><div><b>{dish.name}</b><small>{dish.veg_type} · {dish.prep_minutes} min {dish.allergens?.length ? `· contains ${dish.allergens.join(", ")}` : ""}</small></div><div className="menu-price"><strong>₹{dish.price}</strong><button disabled={busy || !token} onClick={() => addDish(dish)}>Add +</button></div></div>)}</div>
              </div>}
            </>
          )}
        </div>

        <aside className="side-column">
          <section className="genie-card" id="genie">
            <div className="genie-head"><span className="genie-avatar">✳</span><div><span className="eyebrow">YOUR GENIE</span><h3>What sounds good?</h3></div><span className="online-dot" /></div>
            <p className="genie-intro">Ask for a craving, a cuisine, or just a little inspiration.</p>
            {!token && <div className="chat-empty">Set your profile to start chatting with Genie.</div>}
            {token && <div className="chat-log">{chat.length === 0 && <div className="chat-empty">Try “something spicy under ₹300” or “order two dosas”.</div>}{chat.map((item, index) => <div className={`chat-message ${item.from}`} key={index}><span>{item.from === "genie" ? "✳" : "You"}</span><p>{item.text}{item.data?.options?.length > 0 && <small className="chat-options">{item.data.options.map((option) => `${option.name} · ₹${option.price}`).join("  /  ")}</small>}</p></div>)}</div>}
            <form className="chat-form" onSubmit={sendChat}><input value={chatInput} onChange={(e) => setChatInput(e.target.value)} placeholder="Tell Genie what you’re craving…" disabled={!token || busy} /><button aria-label="Send message" disabled={!token || busy}>↑</button></form>
            <div className="genie-foot">✳ Your food restrictions are always respected.</div>
          </section>
          <section className="cart-card"><div className="cart-heading"><span className="eyebrow">YOUR BASKET</span><span className="cart-count">{cart.items?.length || 0}</span></div>
            {cart.items?.length ? <div className="cart-items">{cart.items.map((item) => <div key={item.dish_id}><span>{item.quantity} × {item.name}</span><b>₹{item.subtotal}</b></div>)}</div> : <p className="cart-empty">A good meal is just around the corner.</p>}
            <div className="cart-total"><span>Total</span><b>₹{Number(cart.total || 0).toFixed(2)}</b></div>
            <button className="button-primary full" onClick={previewOrder} disabled={!token || !cart.items?.length || busy}>Review your order <span>→</span></button>
          </section>
          {order && <section className="order-card"><span className="eyebrow">ORDER #{order.order_id}</span><h3>{order.status}</h3><p>₹{order.total} · status updates automatically</p><div className="order-actions"><button className="button-outline" onClick={trackOrder}>Refresh status</button>{["PLACED", "ACCEPTED"].includes(order.status) && <button className="button-outline" onClick={cancelOrder}>Cancel</button>}</div></section>}
        </aside>
      </section>

      <footer className="footer"><a className="brand" href="#"><span className="brand-mark">t.</span><span>Twiggy<span className="brand-light">Genie</span></span></a><span>Good food finds its way to you. <b>✳</b></span></footer>
      {error && <div className="toast" role="alert"><span>{error}</span><button onClick={() => setError("")}>×</button></div>}
      {preview && <div className="modal-backdrop"><section className="preview-modal"><button className="icon-button modal-close" onClick={() => setPreview(null)}>×</button><span className="eyebrow">ONE LAST LOOK</span><h2>Your order, your call.</h2><div className="preview-items">{preview.items.map((item) => <div key={item.dish_id}><span>{item.quantity} × {item.name}</span><b>₹{item.subtotal}</b></div>)}</div><div className="preview-total"><span>Total</span><b>₹{preview.total}</b></div>{preview.requires_additional_confirmation && <p className="high-value-note">This order is over ₹2,000. Confirm below to continue.</p>}<p className="expiry-note">Confirmation expires in 10 minutes.</p><button className="button-primary full" disabled={busy} onClick={() => placeOrder(preview.requires_additional_confirmation)}>Confirm and place order <span>→</span></button><button className="text-button" onClick={() => setPreview(null)}>Not yet</button></section></div>}
    </main>
  );
}

createRoot(document.getElementById("root")).render(<React.StrictMode><App /></React.StrictMode>);

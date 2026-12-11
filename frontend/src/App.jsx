
import React, { useEffect, useState, useRef } from "react";
import { Link, Routes, Route, useLocation, useNavigate, useParams } from "react-router-dom";
import { io } from "socket.io-client";
import api from "./api";

const SOCKET_URL = import.meta.env.VITE_SOCKET_URL || "http://localhost:5000";

function productImage(product) {
  return product?.image_items?.[0]?.image_url
    || product?.images?.[0]?.image_url
    || product?.images?.[0]
    || product?.image_url
    || "";
}

function availabilityLabel(status) {
  return {
    ACTIVE: "Available",
    RESERVED: "Reserved",
    SOLD: "Sold"
  }[status] || status || "Unknown";
}

function recordRecentlyViewed(id) {
  let stored = [];
  try {
    stored = JSON.parse(localStorage.getItem("recentlyViewed") || "[]");
  } catch {
    localStorage.removeItem("recentlyViewed");
  }
  const previous = Array.isArray(stored)
    ? stored.map(Number).filter((value) => Number.isInteger(value) && value > 0).slice(0, 8)
    : [];
  const next = [Number(id), ...previous.filter((value) => value !== Number(id))].slice(0, 8);
  try {
    localStorage.setItem("recentlyViewed", JSON.stringify(next));
  } catch (error) {
    console.error("Could not save recently viewed product:", error);
  }
}

function Header({ user, logout }) {
  return (
    <header>
      <Link className="brand" to="/">ReUse Market</Link>
      <nav>
        <Link to="/">Browse</Link>
        {user ? (
          <>
            <Link to="/sell">Sell</Link>
            <Link to="/orders">Orders</Link>
            <Link to="/messages">Messages</Link>
            <Link to="/profile">Seller Dashboard</Link>
            {user.role === "ADMIN" && <Link to="/admin">Admin</Link>}
            <NotificationsBell user={user} />
            <span>{user.name}</span>
            <button className="small" onClick={logout}>Logout</button>
          </>
        ) : (
          <Link to="/login">Login / Register</Link>
        )}
      </nav>
    </header>
  );
}

function NotificationsBell({ user }) {
  const [notifications, setNotifications] = useState([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!user) return undefined;

    let active = true;
    const loadNotifications = async () => {
      try {
        const response = await api.get("/notifications");
        if (!active) return;
        setNotifications(response.data.notifications || []);
        setUnreadCount(response.data.unread_count || 0);
        setError("");
      } catch (loadError) {
        if (active) {
          setError(loadError.response?.data?.error || "Could not load notifications.");
        }
      }
    };

    loadNotifications();
    const timer = setInterval(loadNotifications, 30000);
    const token = localStorage.getItem("token");
    const socket = io(SOCKET_URL, { auth: { token } });
    socket.on("new_notification", (notification) => {
      setNotifications((old) => [
        notification,
        ...old.filter((item) => item.id !== notification.id)
      ].slice(0, 50));
      if (!notification.is_read) setUnreadCount((count) => count + 1);
    });

    return () => {
      active = false;
      clearInterval(timer);
      socket.disconnect();
    };
  }, [user?.id]);

  const markRead = async (notification) => {
    if (notification.is_read) return;
    try {
      await api.patch(`/notifications/${notification.id}`);
      setNotifications((old) => old.map((item) =>
        item.id === notification.id ? { ...item, is_read: true } : item
      ));
      setUnreadCount((count) => Math.max(0, count - 1));
    } catch (markError) {
      setError(markError.response?.data?.error || "Could not update notification.");
    }
  };

  const markAllRead = async () => {
    try {
      await api.post("/notifications/read-all");
      setNotifications((old) => old.map((item) => ({ ...item, is_read: true })));
      setUnreadCount(0);
      setError("");
    } catch (markError) {
      setError(markError.response?.data?.error || "Could not update notifications.");
    }
  };

  return (
    <div className="notification-menu">
      <button
        type="button"
        className="notification-toggle"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        Notifications{unreadCount > 0 ? ` (${unreadCount})` : ""}
      </button>
      {open && (
        <div className="notification-panel">
          <div className="notification-heading">
            <strong>Notifications</strong>
            <button type="button" className="link" onClick={markAllRead}>Mark all read</button>
          </div>
          {error && <p className="error">{error}</p>}
          {notifications.length ? notifications.map((notification) => (
            <button
              type="button"
              className={`notification-item ${notification.is_read ? "read" : "unread"}`}
              key={notification.id}
              onClick={() => markRead(notification)}
            >
              <span>{notification.message}</span>
              <small>{notification.created_at ? new Date(notification.created_at).toLocaleString("en-IN") : ""}</small>
            </button>
          )) : <p className="empty-notifications">No notifications yet.</p>}
        </div>
      )}
    </div>
  );
}

function App() {
  const [user, setUser] = useState(null);
  const [authReady, setAuthReady] = useState(false);
  const [products, setProducts] = useState([]);
  const [recentProducts, setRecentProducts] = useState([]);
  const [recentlyViewed, setRecentlyViewed] = useState([]);
  const [categories, setCategories] = useState([]);
  const [notice, setNotice] = useState("");
  const [loadingProducts, setLoadingProducts] = useState(false);
  const [recentlyViewedError, setRecentlyViewedError] = useState("");

  const [filters, setFilters] = useState({
    q: "",
    category: "",
    city: "",
    seller: "",
    min_price: "",
    max_price: "",
    sort: "newest"
  });

  const navigate = useNavigate();
  const location = useLocation();

  const smoothScrollTo = (id) => {
    setTimeout(() => {
      document.getElementById(id)?.scrollIntoView({
        behavior: "smooth",
        block: "start"
      });
    }, 100);
  };

  // Restore logged-in user
  useEffect(() => {
    const token = localStorage.getItem("token");
    if (!token) {
      setAuthReady(true);
      return;
    }

    api.get("/profile")
      .then((res) => setUser(res.data.user))
      .catch(() => {
        localStorage.removeItem("token");
        setUser(null);
      })
      .finally(() => setAuthReady(true));
  }, []);

  // Keep seller online while logged in
  useEffect(() => {
    if (!user) return;

    const heartbeat = () => {
      api.post("/presence/heartbeat").catch((error) => {
        console.error("Could not update online status:", error);
      });
    };

    heartbeat();
    const timer = setInterval(heartbeat, 30000);

    return () => clearInterval(timer);
  }, [user]);

  const loadCategories = async () => {
    try {
      const res = await api.get("/categories");
      setCategories(res.data.categories || []);
    } catch (error) {
      console.error("Could not load categories:", error);
    }
  };

  const load = async (e) => {
    if (e) e.preventDefault();

    try {
      setLoadingProducts(true);
      setNotice("");

      const params = Object.fromEntries(
        Object.entries(filters).filter(([key, value]) => value !== "")
      );

      const res = await api.get("/products", { params });
      setProducts(res.data.products || []);
      smoothScrollTo("latest-listings");
    } catch (error) {
      setNotice(
        error.response?.data?.error || "Could not load listings. Check Flask API."
      );
    } finally {
      setLoadingProducts(false);
    }
  };

  const loadRecentProducts = async () => {
    try {
      const res = await api.get("/products/recent");
      setRecentProducts(res.data.products || []);
    } catch (error) {
      console.error("Could not load recent products:", error);
    }
  };

  const loadRecentlyViewed = async () => {
    try {
      let stored = [];
      try {
        stored = JSON.parse(localStorage.getItem("recentlyViewed") || "[]");
      } catch {
        localStorage.removeItem("recentlyViewed");
      }
      const ids = Array.isArray(stored)
        ? [...new Set(stored.map(Number).filter((id) => Number.isInteger(id) && id > 0))].slice(0, 8)
        : [];
      if (!ids.length) {
        setRecentlyViewed([]);
        setRecentlyViewedError("");
        return;
      }

      const response = await api.get("/products/recent", {
        params: { ids: ids.join(",") }
      });
      setRecentlyViewed(response.data.products || []);
      setRecentlyViewedError("");
    } catch (error) {
      console.error("Could not load recently viewed products:", error);
      setRecentlyViewedError("Recently viewed products could not be loaded.");
    }
  };

  useEffect(() => {
    load();
    loadRecentProducts();
    loadCategories();
  }, []);

  useEffect(() => {
    loadRecentlyViewed();
  }, [location.pathname]);

  const updateFilter = (e) => {
    setFilters((old) => ({
      ...old,
      [e.target.name]: e.target.value
    }));
  };

  const resetFilters = async () => {
    const emptyFilters = {
      q: "",
      category: "",
      city: "",
      seller: "",
      min_price: "",
      max_price: "",
      sort: "newest"
    };

    setFilters(emptyFilters);

    try {
      const res = await api.get("/products");
      setProducts(res.data.products || []);
      setNotice("");
      smoothScrollTo("latest-listings");
    } catch {
      setNotice("Could not load listings.");
    }
  };

  const logout = () => {
    localStorage.removeItem("token");
    setUser(null);
    navigate("/");
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const login = async (data, register = false) => {
    const res = await api.post(
      register ? "/auth/register" : "/auth/login",
      data
    );

    localStorage.setItem("token", res.data.access_token);
    setUser(res.data.user);
    navigate("/");
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const addWishlist = async (productId) => {
    if (!localStorage.getItem("token")) {
      navigate("/login");
      return;
    }

    try {
      await api.post(`/wishlist/${productId}`);
      setNotice("Added to wishlist successfully.");
    } catch (error) {
      setNotice(error.response?.data?.error || "Could not add wishlist item.");
    }
  };

  const requestBuy = async (productId) => {
    if (!localStorage.getItem("token")) {
      navigate("/login");
      return;
    }

    try {
      const res = await api.post("/orders", { product_id: productId });
      setNotice(`Purchase request created. Order #${res.data.order.id}`);
      await load();
      await loadRecentProducts();
    } catch (error) {
      setNotice(error.response?.data?.error || "Could not create order.");
    }
  };

  const openProduct = (id) => {
    recordRecentlyViewed(id);
    navigate(`/product/${id}`);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const renderProduct = (p) => {
    const imagePath = productImage(p);

    return (
      <article className="product" key={p.id}>
        <div className="product-image">
          {imagePath && (
            <img
              src={imagePath}
              alt={p.title}
              onError={(e) => {
                e.currentTarget.style.display = "none";
                e.currentTarget.nextElementSibling.style.display = "flex";
              }}
            />
          )}
          <div className="placeholder">Image unavailable</div>
        </div>

        <div className="product-body">
          <small>{p.category} · {p.city}</small>

          <span className={`status-badge ${(p.status || "ACTIVE").toLowerCase()}`}>
            {availabilityLabel(p.status)}
          </span>

          <h3 className="product-title" onClick={() => openProduct(p.id)}>
            {p.title}
          </h3>

          <p>{p.description}</p>

          <p className="price">
            ₹{Number(p.price).toLocaleString("en-IN")}
          </p>

          <p>{p.item_condition?.replace("_", " ")}</p>

          <div className="seller-info">
            <strong>Seller Information</strong>
            <p>Seller: {p.seller?.name || p.seller_name || "Unknown seller"}</p>
            <p>Listing location: {p.city || "Not provided"}</p>
            <p>Seller city: {p.seller?.city || "Not provided"}</p>
            <p>
              <span className={`online-dot ${p.seller?.is_online ? "online" : "offline"}`} />
              {p.seller?.is_online ? "Online" : "Offline"}
            </p>
          </div>

          <button onClick={() => addWishlist(p.id)}>♡ Wishlist</button>
          <button
            className="secondary"
            disabled={p.status !== "ACTIVE"}
            onClick={() => requestBuy(p.id)}
          >
            {p.status === "ACTIVE" ? "Request to Buy" : availabilityLabel(p.status)}
          </button>
        </div>
      </article>
    );
  };

  return (
    <>
      <Header user={user} logout={logout} />

      <main>
        {notice && <p className="notice">{notice}</p>}

        <Routes>
          <Route
            path="/"
            element={
              <>
                <section className="hero" id="home">
                  <h1>Find Your Next Great Deal</h1>
                  <p>Buy and sell quality pre-owned products in your community.</p>
                  <button onClick={() => navigate("/sell")}>Sell Your Product</button>
                </section>

                <form className="panel wide" onSubmit={load}>
                  <h2>Find Products</h2>

                  <input
                    name="q"
                    placeholder="Search products..."
                    value={filters.q}
                    onChange={updateFilter}
                  />

                  <select name="category" value={filters.category} onChange={updateFilter}>
                    <option value="">All Categories</option>
                    {categories.map((category) => (
                      <option key={category.id || category.name} value={category.name}>
                        {category.name}
                      </option>
                    ))}
                  </select>

                  <input name="city" placeholder="City" value={filters.city} onChange={updateFilter} />
                  <input name="seller" placeholder="Seller name" value={filters.seller} onChange={updateFilter} />
                  <input name="min_price" type="number" placeholder="Minimum price" value={filters.min_price} onChange={updateFilter} />
                  <input name="max_price" type="number" placeholder="Maximum price" value={filters.max_price} onChange={updateFilter} />

                  <select name="sort" value={filters.sort} onChange={updateFilter}>
                    <option value="newest">Newest First</option>
                    <option value="popular">Most Popular</option>
                    <option value="relevance">Relevance</option>
                    <option value="price_low">Price: Low to High</option>
                    <option value="price_high">Price: High to Low</option>
                  </select>

                  <button type="submit">Search</button>
                  <button type="button" className="secondary" onClick={resetFilters}>
                    Reset Filters
                  </button>
                </form>

                <section className="recent-section scroll-section" id="recent-products">
                  <h2>Recently Added Products</h2>
                  <p className="section-subtitle">Discover the latest products added by our sellers.</p>
                  {recentProducts.length ? (
                    <div className="products">{recentProducts.map(renderProduct)}</div>
                  ) : (
                    <div className="empty-state">
                      <h3>No Recent Products Yet</h3>
                      <p>Newly listed products will appear here.</p>
                    </div>
                  )}
                </section>

                <section className="recent-section scroll-section">
                  <h2>Recently Viewed Products</h2>
                  {recentlyViewedError && <p className="error">{recentlyViewedError}</p>}
                  {recentlyViewed.length ? (
                    <div className="products">{recentlyViewed.map(renderProduct)}</div>
                  ) : (
                    <div className="empty-state">
                      <p>Products you view will appear here.</p>
                    </div>
                  )}
                </section>

                <section className="scroll-section" id="latest-listings">
                  <h2>Latest Listings ({products.length})</h2>
                  {loadingProducts && <p role="status">Loading listings...</p>}
                  {products.length ? (
                    <div className="products">{products.map(renderProduct)}</div>
                  ) : (
                    <div className="empty-state">
                      <h3>No Products Found</h3>
                      <p>Try changing your search or filters.</p>
                      <button className="secondary" onClick={resetFilters}>Show All Products</button>
                    </div>
                  )}
                </section>
              </>
            }
          />

          <Route path="/login" element={<Auth onSubmit={login} />} />

          <Route
            path="/sell"
            element={
              <Sell
                categories={categories}
                onDone={() => {
                  load();
                  loadRecentProducts();
                  loadCategories();
                  navigate("/");
                  window.scrollTo({ top: 0, behavior: "smooth" });
                }}
              />
            }
          />

          <Route path="/orders" element={<Orders user={user} authReady={authReady} />} />
          <Route path="/profile" element={<Profile categories={categories} />} />
          <Route path="/product/:id" element={<ProductDetails />} />
          <Route path="/messages" element={<Messages />} />
          <Route
            path="/admin"
            element={user?.role === "ADMIN" ? <AdminDashboard /> : <p className="error">Admin access required.</p>}
          />
        </Routes>
      </main>

      <footer>ReUse Market · A community marketplace for pre-owned goods</footer>
    </>
  );
}

function Messages() {
  const [messages, setMessages] = useState([]);
  const [activeTab, setActiveTab] = useState("received");
  const [selected, setSelected] = useState(null);
  const [conversation, setConversation] = useState([]);
  const [reply, setReply] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const loadMessages = async () => {
    try {
      const res = await api.get("/messages");
      setMessages(res.data.messages || []);
      setError("");
    } catch (err) {
      setError(err.response?.data?.error || err.response?.data?.msg || "Could not load messages.");
    } finally {
      setLoading(false);
    }
  };

  const loadConversation = async () => {
    if (!selected) return;
    try {
      const res = await api.get(
        `/messages/${selected.product_id}/${selected.otherUserId}`
      );
      setConversation(res.data.messages || []);
    } catch {
      setError("Could not load conversation.");
    }
  };

  useEffect(() => {
    loadMessages();
  }, []);

  // Receive live messages through Socket.IO
  useEffect(() => {
    const token = localStorage.getItem("token");
    if (!token) return;

    const socket = io(SOCKET_URL, {
      auth: { token },
      transports: ["websocket", "polling"]
    });

    socket.on("new_message", () => {
      loadMessages();
      if (selected) loadConversation();
    });

    socket.on("connect_error", (err) => {
      console.error("Chat connection error:", err.message);
    });

    return () => socket.disconnect();
  }, [selected]);

  const openConversation = async (msg) => {
    const otherUserId = msg.type === "received" ? msg.sender_id : msg.receiver_id;
    setSelected({ ...msg, otherUserId });

    try {
      const res = await api.get(`/messages/${msg.product_id}/${otherUserId}`);
      setConversation(res.data.messages || []);
    } catch {
      setError("Could not load conversation.");
    }
  };

  const sendReply = async (e) => {
    e.preventDefault();
    if (!reply.trim() || !selected) return;

    try {
      await api.post(`/products/${selected.product_id}/messages`, {
        message: reply.trim(),
        receiver_id: selected.otherUserId
      });

      setReply("");
      await loadConversation();
      await loadMessages();
    } catch (err) {
      setError(err.response?.data?.error || err.response?.data?.msg || "Could not send reply.");
    }
  };

  if (loading) return <p>Loading messages...</p>;

  if (selected) {
    return (
      <section className="panel wide messages-page">
        <button onClick={() => setSelected(null)}>← Back to Messages</button>
        <h2>{selected.product_title}</h2>

        <div className="conversation-list">
          {conversation.map((msg) => (
            <div className="conversation-message" key={msg.id}>
              <strong>{msg.sender_name}</strong>
              <p>{msg.message}</p>
              <small>{msg.created_at ? new Date(msg.created_at).toLocaleString("en-IN") : ""}</small>
            </div>
          ))}
        </div>

        <form onSubmit={sendReply} className="reply-form">
          <textarea
            value={reply}
            onChange={(e) => setReply(e.target.value)}
            placeholder="Write your reply..."
            maxLength={2000}
            required
          />
          <button type="submit">Send Reply</button>
        </form>
        {error && <p className="error">{error}</p>}
      </section>
    );
  }

  const filteredMessages = messages.filter((msg) => msg.type === activeTab);

  return (
    <section className="panel wide messages-page">
      <h2>My Messages</h2>
      <div className="message-tabs">
        <button className={activeTab === "received" ? "active" : ""} onClick={() => setActiveTab("received")}>Inbox</button>
        <button className={activeTab === "sent" ? "active" : ""} onClick={() => setActiveTab("sent")}>Sent Messages</button>
      </div>

      {error && <p className="error">{error}</p>}

      {filteredMessages.length === 0 ? (
        <div className="empty-state"><h3>No messages yet</h3></div>
      ) : (
        <div className="messages-list">
          {filteredMessages.map((msg) => (
            <article className="message-card" key={msg.id}>
              <h3>{msg.product_title}</h3>
              <p>
                <strong>{activeTab === "received" ? "From: " : "To: "}</strong>
                {activeTab === "received" ? msg.sender_name : msg.receiver_name}
              </p>
              <p className="message-content">{msg.message}</p>
              <button onClick={() => openConversation(msg)}>Open Conversation / Reply</button>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}

function Auth({ onSubmit }) {
  const [register, setRegister] = useState(false);
  const [form, setForm] = useState({ name: "", email: "", password: "", city: "" });
  const [err, setErr] = useState("");

  const change = (e) => setForm({ ...form, [e.target.name]: e.target.value });

  return (
    <section className="panel">
      <h2>{register ? "Create account" : "Welcome back"}</h2>

      {register && (
        <input name="name" placeholder="Full name" value={form.name} onChange={change} />
      )}

      <input name="email" placeholder="Email" value={form.email} onChange={change} />
      <input name="password" type="password" placeholder="Password (8+ characters)" value={form.password} onChange={change} />

      {register && (
        <input name="city" placeholder="City" value={form.city} onChange={change} />
      )}

      <button onClick={async () => {
        try {
          setErr("");
          await onSubmit(form, register);
        } catch (e) {
          setErr(e.response?.data?.error || "Authentication failed");
        }
      }}>
        {register ? "Register" : "Login"}
      </button>

      {err && <p className="error">{err}</p>}

      <p>
        <button className="link" onClick={() => setRegister(!register)}>
          {register ? "Already registered? Login" : "New here? Create an account"}
        </button>
      </p>
    </section>
  );
}

function loadRazorpayCheckout() {
  if (window.Razorpay) return Promise.resolve();
  return new Promise((resolve, reject) => {
    let script = document.getElementById("razorpay-checkout");
    if (!script) {
      script = document.createElement("script");
      script.id = "razorpay-checkout";
      script.src = "https://checkout.razorpay.com/v1/checkout.js";
      script.async = true;
      document.body.appendChild(script);
    }
    script.addEventListener("load", resolve, { once: true });
    script.addEventListener("error", () => reject(new Error("Could not load secure payment checkout.")), { once: true });
  });
}

function Sell({ onDone, categories }) {
  const [f, setF] = useState({
    title: "",
    description: "",
    category: categories?.[0]?.name || "Electronics",
    item_condition: "GOOD",
    price: "",
    city: ""
  });

  const [images, setImages] = useState([]);
  const [previews, setPreviews] = useState([]);
  const previewUrls = useRef(new Set());
  const [attributesText, setAttributesText] = useState("{}");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (categories.length && !categories.some((c) => c.name === f.category)) {
      setF((old) => ({ ...old, category: categories[0].name }));
    }
  }, [categories]);

  useEffect(() => () => {
    previewUrls.current.forEach((url) => URL.revokeObjectURL(url));
    previewUrls.current.clear();
  }, []);

  const change = (e) => setF({ ...f, [e.target.name]: e.target.value });

  const handleImages = (e) => {
    const files = Array.from(e.target.files || []);
    const allowed = ["image/jpeg", "image/png", "image/webp"];

    if (images.length + files.length > 5) {
      setErr("You can upload a maximum of 5 images.");
      e.target.value = "";
      return;
    }

    if (files.some((file) => !allowed.includes(file.type))) {
      setErr("Please select JPG, PNG or WEBP images only.");
      e.target.value = "";
      return;
    }

    if (files.some((file) => file.size > 5 * 1024 * 1024)) {
      setErr("Each image must be less than 5 MB.");
      e.target.value = "";
      return;
    }

    const newPreviews = files.map((file) => URL.createObjectURL(file));
    newPreviews.forEach((url) => previewUrls.current.add(url));
    setImages((old) => [...old, ...files]);
    setPreviews((old) => [...old, ...newPreviews]);
    setErr("");
    e.target.value = "";
  };

  const removeImage = (index) => {
    const preview = previews[index];
    if (preview) {
      URL.revokeObjectURL(preview);
      previewUrls.current.delete(preview);
    }
    setImages((old) => old.filter((_, itemIndex) => itemIndex !== index));
    setPreviews((old) => old.filter((_, itemIndex) => itemIndex !== index));
  };

  const publish = async () => {
    try {
      setErr("");

      let attributes;
      try {
        attributes = JSON.parse(attributesText || "{}");
        if (!attributes || Array.isArray(attributes) || typeof attributes !== "object") {
          throw new Error("Attributes must be a JSON object.");
        }
      } catch {
        setErr('Enter valid attributes in JSON format, for example: {"Brand":"Dell","RAM":"8GB"}');
        return;
      }

      const formData = new FormData();
      Object.entries(f).forEach(([key, value]) => formData.append(key, value));
      formData.append("attributes", JSON.stringify(attributes));
      images.forEach((image) => formData.append("images", image));

      setLoading(true);
      await api.post("/products", formData);
      onDone();
    } catch (e) {
      setErr(e.response?.data?.error || "Could not create listing. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="panel wide">
      <h2>List a pre-owned product</h2>

      <label>Product title</label>
      <input name="title" placeholder="Product title" value={f.title} onChange={change} />

      <label>Description</label>
      <textarea name="description" placeholder="Describe your product" value={f.description} onChange={change} />

      <label>Category</label>
      <select name="category" value={f.category} onChange={change}>
        {categories.map((category) => (
          <option key={category.id || category.name} value={category.name}>{category.name}</option>
        ))}
      </select>

      <label>Price (₹)</label>
      <input name="price" type="number" min="0.01" step="0.01" placeholder="Price" value={f.price} onChange={change} />

      <label>City</label>
      <input name="city" placeholder="City" value={f.city} onChange={change} />

      <label>Condition</label>
      <select name="item_condition" value={f.item_condition} onChange={change}>
        <option value="LIKE_NEW">Like new</option>
        <option value="GOOD">Good</option>
        <option value="FAIR">Fair</option>
      </select>

      <div className="image-upload">
        <label htmlFor="product-images">Upload product images (maximum 5)</label>
        <input
          id="product-images"
          type="file"
          accept="image/jpeg,image/png,image/webp"
          multiple
          onChange={handleImages}
        />

        <div className="image-preview-list">
          {previews.map((url, index) => (
            <div className="image-preview" key={url}>
              <img src={url} alt={`Product preview ${index + 1}`} />
              <button
                type="button"
                className="remove-image"
                aria-label={`Remove image ${index + 1}`}
                onClick={() => removeImage(index)}
              >
                Remove
              </button>
            </div>
          ))}
        </div>
      </div>

      <label>Product attributes (JSON format)</label>
      <textarea
        value={attributesText}
        onChange={(e) => setAttributesText(e.target.value)}
        placeholder='{"Brand":"Dell","RAM":"8GB","Storage":"256GB SSD"}'
        rows="4"
      />

      <button onClick={publish} disabled={loading}>
        {loading ? "Publishing..." : "Publish listing"}
      </button>

      {err && <p className="error">{err}</p>}
    </section>
  );
}

function Orders({ user, authReady }) {
  const [orders, setOrders] = useState([]);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);
  const [busyOrder, setBusyOrder] = useState(null);
  const [reviewForm, setReviewForm] = useState({});
  const [notice, setNotice] = useState("");

  const loadOrders = async () => {
    try {
      const response = await api.get("/orders");
      setOrders(response.data.orders || []);
      setErr("");
    } catch (error) {
      setErr(error.response?.data?.error || "Please log in to view orders.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!authReady) return;
    if (!user) {
      setErr("Please log in to view orders.");
      setLoading(false);
      return;
    }
    loadOrders();
  }, [authReady, user?.id]);

  const updateOrder = async (order, nextStatus) => {
    try {
      setBusyOrder(order.id);
      setErr("");
      const payload = { order_status: nextStatus };
      if (nextStatus === "SHIPPED") {
        const tracking = window.prompt("Enter the shipment tracking number:");
        if (!tracking?.trim()) return;
        payload.tracking_number = tracking.trim();
      }
      await api.patch(`/orders/${order.id}/status`, payload);
      await loadOrders();
    } catch (error) {
      setErr(error.response?.data?.error || "Could not update order status.");
    } finally {
      setBusyOrder(null);
    }
  };

  const cancelOrder = async (order) => {
    if (!window.confirm(`Cancel order #${order.id}?`)) return;
    try {
      setBusyOrder(order.id);
      await api.post(`/orders/${order.id}/cancel`);
      await loadOrders();
    } catch (error) {
      setErr(error.response?.data?.error || "Could not cancel this order.");
    } finally {
      setBusyOrder(null);
    }
  };

  const payForOrder = async (order) => {
    try {
      setBusyOrder(order.id);
      setErr("");
      const payment = await api.post("/payments/create-order", { order_id: order.id });
      await loadRazorpayCheckout();
      const checkout = new window.Razorpay({
        key: payment.data.key_id,
        amount: payment.data.razorpay_order.amount,
        currency: payment.data.razorpay_order.currency,
        name: "ReUse Market",
        description: `Order #${order.id}`,
        order_id: payment.data.razorpay_order.id,
        handler: async (result) => {
          try {
            await api.post("/payments/verify", {
              order_id: order.id,
              razorpay_payment_id: result.razorpay_payment_id,
              razorpay_signature: result.razorpay_signature
            });
            setNotice("Payment verified successfully.");
            await loadOrders();
          } catch (verifyError) {
            setErr(verifyError.response?.data?.error || "Payment could not be verified.");
          } finally {
            setBusyOrder(null);
          }
        },
        modal: {
          ondismiss: () => setBusyOrder(null)
        },
        theme: { color: "#246b45" }
      });
      checkout.open();
    } catch (error) {
      setErr(error.response?.data?.error || error.message || "Could not start payment.");
      setBusyOrder(null);
    }
  };

  const submitReview = async (e, order) => {
    e.preventDefault();
    const form = reviewForm[order.id] || { rating: "5", comment: "" };
    try {
      setBusyOrder(order.id);
      await api.post(`/orders/${order.id}/reviews`, {
        rating: Number(form.rating),
        comment: form.comment
      });
      setNotice("Thank you for reviewing this purchase.");
      await loadOrders();
    } catch (error) {
      setErr(error.response?.data?.error || "Could not submit review.");
    } finally {
      setBusyOrder(null);
    }
  };

  const purchases = orders.filter((o) => o.order_type === "purchase");
  const sales = orders.filter((o) => o.order_type === "sale");

  const renderOrders = (items) => (
    <div className="order-list">
      {items.map((o) => (
        <article className="order-card" key={o.id}>
          <div className="order-card-header">
            <h3>Order #{o.id}</h3>
            <span className={`order-status ${(o.order_status || o.status).toLowerCase()}`}>
              {o.order_status || o.status}
            </span>
          </div>

          {o.product && (
            <div className="order-product">
              {productImage(o.product) && (
                <img src={productImage(o.product)} alt={o.product.title} />
              )}
              <div>
                <h3>{o.product.title}</h3>
                <p>Product #{o.product_id}</p>
                <strong>₹{Number(o.amount).toLocaleString("en-IN")}</strong>
              </div>
            </div>
          )}

          <p>Buyer: {o.buyer_name}</p>
          <p>Seller: {o.seller_name}</p>
          <p>Payment: {o.payment_status || o.status}</p>
          {o.tracking_number && <p>Tracking: {o.tracking_number}</p>}

          {o.order_type === "sale" && o.order_status === "PLACED" && (
            <button disabled={busyOrder === o.id} onClick={() => updateOrder(o, "CONFIRMED")}>
              Confirm Order
            </button>
          )}
          {o.order_type === "sale" && o.order_status === "CONFIRMED" && (
            <button disabled={busyOrder === o.id} onClick={() => updateOrder(o, "SHIPPED")}>
              Mark Shipped
            </button>
          )}
          {o.order_type === "sale" && o.order_status === "SHIPPED" && (
            <button disabled={busyOrder === o.id} onClick={() => updateOrder(o, "DELIVERED")}>
              Mark Delivered
            </button>
          )}
          {o.order_type === "purchase" && o.payment_status === "PENDING" && o.order_status !== "CANCELLED" && (
            <button disabled={busyOrder === o.id} onClick={() => payForOrder(o)}>
              {busyOrder === o.id ? "Opening payment..." : "Pay Securely"}
            </button>
          )}
          {["PLACED", "CONFIRMED"].includes(o.order_status) && o.payment_status !== "PAID" && (
            <button className="secondary" disabled={busyOrder === o.id} onClick={() => cancelOrder(o)}>
              Cancel Order
            </button>
          )}
          {o.order_type === "purchase" && o.order_status === "DELIVERED"
            && o.payment_status === "PAID" && !o.has_reviewed && (
              <form className="review-form" onSubmit={(e) => submitReview(e, o)}>
                <label htmlFor={`rating-${o.id}`}>Rate the seller</label>
                <select
                  id={`rating-${o.id}`}
                  value={reviewForm[o.id]?.rating || "5"}
                  onChange={(e) => setReviewForm((old) => ({
                    ...old,
                    [o.id]: { ...old[o.id], rating: e.target.value }
                  }))}
                >
                  {[5, 4, 3, 2, 1].map((rating) => (
                    <option key={rating} value={rating}>{rating} star{rating === 1 ? "" : "s"}</option>
                  ))}
                </select>
                <textarea
                  maxLength={1000}
                  value={reviewForm[o.id]?.comment || ""}
                  onChange={(e) => setReviewForm((old) => ({
                    ...old,
                    [o.id]: { ...old[o.id], comment: e.target.value }
                  }))}
                  placeholder="Share your experience (optional)"
                />
                <button type="submit" disabled={busyOrder === o.id}>Submit Review</button>
              </form>
            )}
        </article>
      ))}
      {items.length === 0 && <p>No orders yet.</p>}
    </div>
  );

  if (loading) return <p role="status">Loading orders...</p>;
  if (err && !orders.length) return <p className="error">{err}</p>;

  return (
    <section>
      {notice && <p className="success">{notice}</p>}
      {err && <p className="error">{err}</p>}
      <h2>My Purchases</h2>
      {renderOrders(purchases)}
      <h2>My Sales</h2>
      {renderOrders(sales)}
    </section>
  );
}

function Profile({ categories = [] }) {
  const [profile, setProfile] = useState(null);
  const [showEdit, setShowEdit] = useState(false);
  const [editingProduct, setEditingProduct] = useState(null);
  const [editingImages, setEditingImages] = useState([]);
  const [removedImageIds, setRemovedImageIds] = useState([]);
  const [legacyImage, setLegacyImage] = useState("");
  const [removeLegacyImage, setRemoveLegacyImage] = useState(false);
  const [newProductImages, setNewProductImages] = useState([]);
  const [newProductPreviews, setNewProductPreviews] = useState([]);
  const [attributesText, setAttributesText] = useState("{}");
  const editPreviewUrls = useRef(new Set());

  const [form, setForm] = useState({ name: "", phone: "", city: "" });
  const [editForm, setEditForm] = useState({
    title: "", description: "", category: "", price: "", city: "", item_condition: "GOOD", status: "ACTIVE"
  });

  const [message, setMessage] = useState("");
  const [err, setErr] = useState("");
  const editFormRef = useRef(null);

  useEffect(() => () => {
    editPreviewUrls.current.forEach((url) => URL.revokeObjectURL(url));
    editPreviewUrls.current.clear();
  }, []);

  useEffect(() => {
    api.get("/profile")
      .then((res) => {
        const data = res.data;
        setProfile(data);
        setForm({
          name: data.user.name || "",
          phone: data.user.phone || "",
          city: data.user.city || ""
        });
      })
      .catch((e) => setErr(e.response?.data?.error || "Could not load profile."));
  }, []);

  const handleChange = (e) => setForm({ ...form, [e.target.name]: e.target.value });

  const clearEditPreviews = () => {
    editPreviewUrls.current.forEach((url) => URL.revokeObjectURL(url));
    editPreviewUrls.current.clear();
    setNewProductImages([]);
    setNewProductPreviews([]);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setMessage("");
    setErr("");

    try {
      const res = await api.put("/profile", form);
      setProfile((old) => ({ ...old, user: res.data.user }));
      setForm({
        name: res.data.user.name || "",
        phone: res.data.user.phone || "",
        city: res.data.user.city || ""
      });
      setMessage("Profile updated successfully!");
      setShowEdit(false);
    } catch (e) {
      setErr(e.response?.data?.error || "Could not update profile.");
    }
  };

  const startEditing = (product) => {
    clearEditPreviews();
    setEditingProduct(product.id);
    setEditForm({
      title: product.title || "",
      description: product.description || "",
      category: product.category || "",
      price: product.price || "",
      city: product.city || "",
      item_condition: product.item_condition || "GOOD",
      status: product.status || "ACTIVE"
    });
    const imageItems = product.image_items || [];
    setEditingImages(imageItems);
    setRemovedImageIds([]);
    setLegacyImage(
      product.image_url && !imageItems.some((image) => image.image_url === product.image_url)
        ? product.image_url
        : ""
    );
    setRemoveLegacyImage(false);
    setAttributesText(JSON.stringify(product.attributes || {}, null, 2));
    setMessage("");
    setErr("");

    setTimeout(() => {
      editFormRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 150);
  };

  const handleProductUpdate = async (e) => {
    e.preventDefault();
    setMessage("");
    setErr("");

    try {
      let attributes;
      try {
        attributes = JSON.parse(attributesText || "{}");
        if (!attributes || Array.isArray(attributes) || typeof attributes !== "object") {
          throw new Error("Attributes must be an object.");
        }
      } catch {
        setErr("Enter valid product attributes as a JSON object.");
        return;
      }

      const payload = new FormData();
      Object.entries(editForm).forEach(([key, value]) => payload.append(key, value));
      payload.append("attributes", JSON.stringify(attributes));
      payload.append("remove_image_ids", JSON.stringify(removedImageIds));
      payload.append("remove_legacy_image", String(removeLegacyImage));
      newProductImages.forEach((image) => payload.append("images", image));
      const res = await api.put(`/products/${editingProduct}`, payload);

      setProfile((old) => ({
        ...old,
        selling_products: old.selling_products.map((p) =>
          p.id === editingProduct ? res.data.product : p
        )
      }));

      setEditingProduct(null);
      clearEditPreviews();
      setMessage("Product updated successfully!");
    } catch (e) {
      setErr(e.response?.data?.error || "Could not update product.");
    }
  };

  const handleEditImages = (e) => {
    const files = Array.from(e.target.files || []);
    const allowed = ["image/jpeg", "image/png", "image/webp"];
    const existingCount = editingImages.length - removedImageIds.length
      + (legacyImage && !removeLegacyImage ? 1 : 0)
      + newProductImages.length;

    if (existingCount + files.length > 5) {
      setErr("A listing can have a maximum of 5 images.");
      e.target.value = "";
      return;
    }
    if (files.some((file) => !allowed.includes(file.type))) {
      setErr("Please select JPG, PNG or WEBP images only.");
      e.target.value = "";
      return;
    }
    if (files.some((file) => file.size > 5 * 1024 * 1024)) {
      setErr("Each image must be 5 MB or smaller.");
      e.target.value = "";
      return;
    }

    const previews = files.map((file) => URL.createObjectURL(file));
    previews.forEach((url) => editPreviewUrls.current.add(url));
    setNewProductImages((old) => [...old, ...files]);
    setNewProductPreviews((old) => [...old, ...previews]);
    setErr("");
    e.target.value = "";
  };

  const removeNewProductImage = (index) => {
    const preview = newProductPreviews[index];
    if (preview) {
      URL.revokeObjectURL(preview);
      editPreviewUrls.current.delete(preview);
    }
    setNewProductImages((old) => old.filter((_, itemIndex) => itemIndex !== index));
    setNewProductPreviews((old) => old.filter((_, itemIndex) => itemIndex !== index));
  };

  const handleDelete = async (product) => {
    if (!window.confirm("Are you sure you want to delete this listing?")) return;

    setMessage("");
    setErr("");

    try {
      await api.delete(`/products/${product.id}`);
      setProfile((old) => ({
        ...old,
        selling_products: old.selling_products.map((p) =>
          p.id === product.id ? { ...p, is_hidden: true } : p
        ),
        stats: {
          ...old.stats,
          total_listings: Math.max(0, old.stats.total_listings - 1),
          active_listings: Math.max(0, old.stats.active_listings - 1)
        }
      }));
      setMessage("Product deleted successfully!");
    } catch (e) {
      setErr(e.response?.data?.error || "Could not delete product.");
    }
  };

  const renderOrders = (items) => (
    <div className="profile-items">
      {items?.map((item) => {
        const order = item.order;
        const product = item.product;

        return (
          <article className="profile-item" key={order.id}>
            {productImage(product) && <img src={productImage(product)} alt={product.title} />}
            <div>
              <h4>{product?.title || `Product #${order.product_id}`}</h4>
              <p>Order #{order.id}</p>
              <p>Amount: ₹{Number(order.amount).toLocaleString("en-IN")}</p>
              <p>Status: {order.status}</p>
            </div>
          </article>
        );
      })}
      {!items?.length && <p>No records yet.</p>}
    </div>
  );

  if (err && !profile) return <p className="error">{err}</p>;
  if (!profile) return <p>Loading profile...</p>;

  const stats = profile.stats || {};

  return (
    <section className="panel wide">
      <h2>Seller Dashboard & Profile</h2>

      <div className="profile-info">
        <h3>{profile.user.name}</h3>
        <p>Email: {profile.user.email}</p>
        <p>Phone: {profile.user.phone || "Not provided"}</p>
        <p>City: {profile.user.city || "Not provided"}</p>
        <button onClick={() => setShowEdit(!showEdit)}>
          {showEdit ? "Close Edit" : "Edit Profile"}
        </button>
      </div>

      {showEdit && (
        <form onSubmit={handleSubmit} className="profile-form">
          <h3>Edit Profile</h3>
          <label>Name</label>
          <input name="name" value={form.name} onChange={handleChange} required />
          <label>Phone</label>
          <input name="phone" value={form.phone} onChange={handleChange} />
          <label>City</label>
          <input name="city" value={form.city} onChange={handleChange} />
          <button type="submit">Save Changes</button>
        </form>
      )}

      {message && <p className="success">{message}</p>}
      {err && <p className="error">{err}</p>}

      <h3>My Activity</h3>
      <div className="profile-stats">
        <div><strong>{stats.total_listings || 0}</strong><p>Total Listings</p></div>
        <div><strong>{stats.active_listings || 0}</strong><p>Active Listings</p></div>
        <div><strong>{stats.sold_listings || 0}</strong><p>Sold Listings</p></div>
        <div><strong>{stats.total_views || 0}</strong><p>Total Product Views</p></div>
        <div><strong>₹{Number(stats.total_sales || 0).toLocaleString("en-IN")}</strong><p>Total Sales</p></div>
        <div><strong>{stats.seller_rating ? `${stats.seller_rating} / 5` : "—"}</strong><p>Seller Rating</p></div>
        <div><strong>{stats.products_bought || 0}</strong><p>Products Bought</p></div>
        <div><strong>{stats.pending_purchases || 0}</strong><p>Pending Purchases</p></div>
        <div><strong>{stats.pending_sales || 0}</strong><p>Pending Sales</p></div>
        <div><strong>{stats.wishlist_count || 0}</strong><p>Wishlist</p></div>
      </div>

      <h3>My Selling Products</h3>

      {editingProduct && (
        <form ref={editFormRef} className="profile-form" onSubmit={handleProductUpdate}>
          <h3>Edit Product Listing</h3>

          <label>Product Title</label>
          <input value={editForm.title} onChange={(e) => setEditForm({ ...editForm, title: e.target.value })} required />

          <label>Description</label>
          <textarea value={editForm.description} onChange={(e) => setEditForm({ ...editForm, description: e.target.value })} required />

          <label>Category</label>
          <select value={editForm.category} onChange={(e) => setEditForm({ ...editForm, category: e.target.value })} required>
            {!categories.some((category) => category.name === editForm.category) && (
              <option value={editForm.category}>{editForm.category}</option>
            )}
            {categories.map((category) => (
              <option key={category.id} value={category.name}>{category.name}</option>
            ))}
          </select>

          <label>Price (₹)</label>
          <input type="number" min="0.01" step="0.01" value={editForm.price} onChange={(e) => setEditForm({ ...editForm, price: e.target.value })} required />

          <label>City</label>
          <input value={editForm.city} onChange={(e) => setEditForm({ ...editForm, city: e.target.value })} required />

          <label>Condition</label>
          <select value={editForm.item_condition} onChange={(e) => setEditForm({ ...editForm, item_condition: e.target.value })}>
            <option value="LIKE_NEW">Like New</option>
            <option value="GOOD">Good</option>
            <option value="FAIR">Fair</option>
          </select>

          <label>Availability</label>
          <select value={editForm.status} onChange={(e) => setEditForm({ ...editForm, status: e.target.value })}>
            <option value="ACTIVE">Available</option>
            <option value="RESERVED">Reserved</option>
            <option value="SOLD">Sold</option>
          </select>

          <label>Product attributes (JSON)</label>
          <textarea
            value={attributesText}
            onChange={(e) => setAttributesText(e.target.value)}
            rows="4"
          />

          <label>Edit product images (maximum 5)</label>
          <div className="edit-image-grid">
            {editingImages.filter((image) => !removedImageIds.includes(image.id)).map((image) => (
              <div className="image-preview" key={image.id}>
                <img src={image.image_url} alt="Current product" />
                <button
                  type="button"
                  className="remove-image"
                  onClick={() => setRemovedImageIds((old) => [...old, image.id])}
                >
                  Remove
                </button>
              </div>
            ))}
            {legacyImage && !removeLegacyImage && (
              <div className="image-preview" key="legacy-image">
                <img src={legacyImage} alt="Current product" />
                <button
                  type="button"
                  className="remove-image"
                  onClick={() => setRemoveLegacyImage(true)}
                >
                  Remove
                </button>
              </div>
            )}
            {newProductPreviews.map((url, index) => (
              <div className="image-preview" key={url}>
                <img src={url} alt={`New product image ${index + 1}`} />
                <button
                  type="button"
                  className="remove-image"
                  onClick={() => removeNewProductImage(index)}
                >
                  Remove
                </button>
              </div>
            ))}
          </div>
          {removeLegacyImage && (
            <button type="button" className="secondary" onClick={() => setRemoveLegacyImage(false)}>
              Keep existing cover image
            </button>
          )}
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp"
            multiple
            onChange={handleEditImages}
          />

          <button type="submit">Save Product</button>
          <button type="button" className="secondary" onClick={() => {
            setEditingProduct(null);
            clearEditPreviews();
          }}>Cancel</button>
        </form>
      )}

      <div className="profile-items">
        {profile.selling_products?.map((product) => (
          <article className="profile-item" key={product.id}>
            {productImage(product) && <img src={productImage(product)} alt={product.title} />}
            <div>
              <h4>{product.title}</h4>
              <p>₹{Number(product.price).toLocaleString("en-IN")}</p>
              <p>Category: {product.category}</p>
              <p>Status: {availabilityLabel(product.status)}</p>
              <p>Views: {product.view_count || 0}</p>

              {product.status === "ACTIVE" && !product.is_hidden && (
                <>
                  <button className="secondary" onClick={() => startEditing(product)}>Edit Listing</button>
                  <button className="secondary" onClick={() => handleDelete(product)}>Remove Listing</button>
                </>
              )}
              {product.is_hidden && (
                <button className="secondary" onClick={async () => {
                  try {
                    await api.post(`/products/${product.id}/restore`);
                    const refreshed = await api.get("/profile");
                    setProfile(refreshed.data);
                    setMessage("Listing restored.");
                  } catch (restoreError) {
                    setErr(restoreError.response?.data?.error || "Could not restore listing.");
                  }
                }}>Restore Listing</button>
              )}
            </div>
          </article>
        ))}
        {!profile.selling_products?.length && <p>You have not listed any products yet.</p>}
      </div>

      <h3>My Purchases</h3>
      {renderOrders(profile.purchases)}

      <h3>My Sales</h3>
      {renderOrders(profile.sales)}

      <h3>My Wishlist</h3>
      <div className="profile-items">
        {profile.wishlist?.map((product) => (
          <article className="profile-item" key={product.id}>
            {productImage(product) && <img src={productImage(product)} alt={product.title} />}
            <div>
              <h4>{product.title}</h4>
              <p>₹{Number(product.price).toLocaleString("en-IN")}</p>
              <p>{product.category} · {product.city}</p>
            </div>
          </article>
        ))}
        {!profile.wishlist?.length && <p>Your wishlist is empty.</p>}
      </div>
    </section>
  );
}

function AdminDashboard() {
  const [tab, setTab] = useState("overview");
  const [dashboard, setDashboard] = useState(null);
  const [users, setUsers] = useState([]);
  const [products, setProducts] = useState([]);
  const [reports, setReports] = useState([]);
  const [categories, setCategories] = useState([]);
  const [orders, setOrders] = useState([]);
  const [newCategory, setNewCategory] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadAdminData = async () => {
    try {
      setLoading(true);
      const responses = await Promise.all([
        api.get("/admin/dashboard"),
        api.get("/admin/users"),
        api.get("/admin/products"),
        api.get("/admin/reports"),
        api.get("/admin/categories"),
        api.get("/admin/orders")
      ]);
      setDashboard(responses[0].data);
      setUsers(responses[1].data.users || []);
      setProducts(responses[2].data.products || []);
      setReports(responses[3].data.reports || []);
      setCategories(responses[4].data.categories || []);
      setOrders(responses[5].data.orders || []);
      setError("");
    } catch (loadError) {
      setError(loadError.response?.data?.error || "Could not load admin data.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAdminData();
  }, []);

  const updateUser = async (e, user) => {
    e.preventDefault();
    try {
      const form = new FormData(e.currentTarget);
      await api.patch(`/admin/users/${user.id}`, {
        role: form.get("role"),
        is_active: form.get("is_active") === "on"
      });
      setNotice("User updated.");
      await loadAdminData();
    } catch (updateError) {
      setError(updateError.response?.data?.error || "Could not update user.");
    }
  };

  const updateProduct = async (e, product) => {
    e.preventDefault();
    try {
      const form = new FormData(e.currentTarget);
      await api.patch(`/admin/products/${product.id}`, {
        status: form.get("status"),
        is_hidden: form.get("is_hidden") === "on"
      });
      setNotice("Product updated.");
      await loadAdminData();
    } catch (updateError) {
      setError(updateError.response?.data?.error || "Could not update product.");
    }
  };

  const updateReport = async (e, report) => {
    e.preventDefault();
    try {
      const form = new FormData(e.currentTarget);
      await api.patch(`/admin/reports/${report.id}`, { status: form.get("status") });
      setNotice("Report status updated.");
      await loadAdminData();
    } catch (updateError) {
      setError(updateError.response?.data?.error || "Could not update report.");
    }
  };

  const createCategory = async (e) => {
    e.preventDefault();
    try {
      await api.post("/categories", { name: newCategory.trim() });
      setNewCategory("");
      setNotice("Category created.");
      await loadAdminData();
    } catch (createError) {
      setError(createError.response?.data?.error || "Could not create category.");
    }
  };

  const toggleCategory = async (category) => {
    try {
      await api.put(`/categories/${category.id}`, { is_active: !category.is_active });
      await loadAdminData();
      setNotice("Category updated.");
    } catch (updateError) {
      setError(updateError.response?.data?.error || "Could not update category.");
    }
  };

  if (loading && !dashboard) return <p role="status">Loading admin dashboard...</p>;

  return (
    <section className="panel wide admin-dashboard">
      <h2>Admin Dashboard</h2>
      {error && <p className="error">{error}</p>}
      {notice && <p className="success">{notice}</p>}

      <div className="admin-tabs" role="tablist">
        {["overview", "users", "products", "categories", "reports", "orders"].map((item) => (
          <button
            type="button"
            key={item}
            className={tab === item ? "active" : "secondary"}
            onClick={() => setTab(item)}
          >
            {item[0].toUpperCase() + item.slice(1)}
          </button>
        ))}
      </div>

      {loading && <p role="status">Refreshing admin data...</p>}

      {tab === "overview" && dashboard && (
        <div className="profile-stats admin-stats">
          <div><strong>{dashboard.users}</strong><p>Users</p></div>
          <div><strong>{dashboard.active_users}</strong><p>Active users</p></div>
          <div><strong>{dashboard.products}</strong><p>Listings</p></div>
          <div><strong>{dashboard.active_products}</strong><p>Active listings</p></div>
          <div><strong>{dashboard.orders}</strong><p>Orders</p></div>
          <div><strong>{dashboard.paid_orders}</strong><p>Verified payments</p></div>
          <div><strong>{dashboard.open_reports}</strong><p>Open reports</p></div>
        </div>
      )}

      {tab === "users" && (
        <div className="admin-record-list">
          {users.map((user) => (
            <form className="admin-record" key={user.id} onSubmit={(e) => updateUser(e, user)}>
              <div><strong>{user.name}</strong><p>{user.email} · {user.city || "No city"}</p></div>
              <select name="role" defaultValue={user.role} aria-label={`Role for ${user.name}`}>
                <option value="USER">User</option>
                <option value="ADMIN">Admin</option>
              </select>
              <label className="checkbox-label">
                <input type="checkbox" name="is_active" defaultChecked={user.is_active} />
                Active
              </label>
              <button type="submit">Save</button>
            </form>
          ))}
        </div>
      )}

      {tab === "products" && (
        <div className="admin-record-list">
          {products.map((product) => (
            <form className="admin-record" key={product.id} onSubmit={(e) => updateProduct(e, product)}>
              <div><strong>{product.title}</strong><p>{product.city} · {product.category}</p></div>
              <select name="status" defaultValue={product.status} aria-label={`Status for ${product.title}`}>
                <option value="ACTIVE">Available</option>
                <option value="RESERVED">Reserved</option>
                <option value="SOLD">Sold</option>
              </select>
              <label className="checkbox-label">
                <input type="checkbox" name="is_hidden" defaultChecked={product.is_hidden} />
                Hidden
              </label>
              <button type="submit">Save</button>
            </form>
          ))}
        </div>
      )}

      {tab === "categories" && (
        <>
          <form className="category-create-form" onSubmit={createCategory}>
            <input
              value={newCategory}
              onChange={(e) => setNewCategory(e.target.value)}
              placeholder="New category name"
              maxLength={100}
              required
            />
            <button type="submit">Add Category</button>
          </form>
          <div className="admin-record-list">
            {categories.map((category) => (
              <div className="admin-record" key={category.id}>
                <strong>{category.name}</strong>
                <span>{category.is_active ? "Active" : "Inactive"}</span>
                <button type="button" className="secondary" onClick={() => toggleCategory(category)}>
                  {category.is_active ? "Deactivate" : "Activate"}
                </button>
              </div>
            ))}
          </div>
        </>
      )}

      {tab === "reports" && (
        <div className="admin-record-list">
          {reports.map((report) => (
            <form className="admin-record report-record" key={report.id} onSubmit={(e) => updateReport(e, report)}>
              <div>
                <strong>{report.product_title}</strong>
                <p>{report.reason} · {report.reporter_name}</p>
                <p>{report.details}</p>
              </div>
              <select name="status" defaultValue={report.status} aria-label={`Report ${report.id} status`}>
                {["OPEN", "REVIEWED", "RESOLVED", "DISMISSED"].map((status) => (
                  <option key={status} value={status}>{status}</option>
                ))}
              </select>
              <button type="submit">Save</button>
            </form>
          ))}
          {!reports.length && <p>No reports submitted.</p>}
        </div>
      )}

      {tab === "orders" && (
        <div className="admin-record-list">
          {orders.map((order) => (
            <article className="admin-record" key={order.id}>
              <div>
                <strong>Order #{order.id} · Product #{order.product_id}</strong>
                <p>Order status: {order.order_status} · Payment: {order.payment_status}</p>
                <p>{order.tracking_number ? `Tracking: ${order.tracking_number}` : "No tracking number"}</p>
              </div>
              <span>₹{Number(order.amount).toLocaleString("en-IN")}</span>
            </article>
          ))}
          {!orders.length && <p>No orders yet.</p>}
        </div>
      )}
    </section>
  );
}

function ProductDetails() {
  const { id } = useParams();
  const navigate = useNavigate();

  const [product, setProduct] = useState(null);
  const [error, setError] = useState("");
  const [messageText, setMessageText] = useState("");
  const [sending, setSending] = useState(false);
  const [messageStatus, setMessageStatus] = useState("");
  const [showContact, setShowContact] = useState(false);
  const [activeImage, setActiveImage] = useState("");
  const [showReport, setShowReport] = useState(false);
  const [reportReason, setReportReason] = useState("MISLEADING");
  const [reportDetails, setReportDetails] = useState("");
  const [reportStatus, setReportStatus] = useState("");

  useEffect(() => {
    setProduct(null);
    setError("");
    recordRecentlyViewed(id);

    api.get(`/products/${id}`)
      .then((res) => {
        const data = res.data.product || res.data;
        setProduct(data);
        const firstImage = data.image_items?.[0]?.image_url
          || data.images?.[0]?.image_url
          || data.images?.[0]
          || data.image_url
          || "";
        setActiveImage(firstImage);
      })
      .catch((err) => setError(err.response?.data?.error || "Could not load product details."));
  }, [id]);

  const sendMessage = async (e) => {
    e.preventDefault();

    if (!localStorage.getItem("token")) {
      navigate("/login");
      return;
    }

    if (!messageText.trim()) {
      setMessageStatus("Please enter a message.");
      return;
    }

    try {
      setSending(true);
      setMessageStatus("");

      const res = await api.post(`/products/${id}/messages`, {
        message: messageText.trim()
      });

      setMessageStatus(res.data.message || "Message sent successfully.");
      setMessageText("");
      setShowContact(false);
    } catch (err) {
      setMessageStatus(err.response?.data?.error || err.message || "Could not send message.");
    } finally {
      setSending(false);
    }
  };

  const submitReport = async (e) => {
    e.preventDefault();
    if (!localStorage.getItem("token")) {
      navigate("/login");
      return;
    }

    try {
      await api.post(`/products/${id}/reports`, {
        reason: reportReason,
        details: reportDetails.trim()
      });
      setReportStatus("Report submitted for review.");
      setShowReport(false);
      setReportDetails("");
    } catch (reportError) {
      setReportStatus(reportError.response?.data?.error || "Could not submit report.");
    }
  };

  if (error) return <p className="error">{error}</p>;
  if (!product) return <p>Loading product details...</p>;

  const images = product.image_items?.length
    ? product.image_items.map((image) => image.image_url)
    : product.images?.length
      ? product.images.map((image) => typeof image === "string" ? image : image.image_url)
    : product.image_url ? [product.image_url] : [];

  const seller = product.seller || {};

  return (
    <section className="panel wide">
      <div className="product-details">
        <div className="product-gallery">
          {activeImage && (
            <img src={activeImage} alt={product.title} className="details-image" />
          )}

          {images.length > 1 && (
            <div className="product-thumbnails">
              {images.map((image, index) => (
                <button
                  type="button"
                  className={activeImage === image ? "thumbnail active" : "thumbnail"}
                  key={`${image}-${index}`}
                  onClick={() => setActiveImage(image)}
                >
                  <img src={image} alt={`${product.title} ${index + 1}`} />
                </button>
              ))}
            </div>
          )}
        </div>

        <div>
          <small>{product.category} · {product.city}</small>
          <h2>{product.title}</h2>
          <h3>₹{Number(product.price).toLocaleString("en-IN")}</h3>
          <p>{product.description}</p>
          <p>Condition: {product.item_condition?.replace("_", " ")}</p>
          <p>Status: {availabilityLabel(product.status)}</p>
          <p>Listing location: {product.city || "Not provided"}</p>

          <div className="product-views">
            <span>👁</span>
            <strong>{product.view_count || 0} views</strong>
          </div>

          <div className="seller-info">
            <strong>Seller Information</strong>
            <p>Seller: {seller.name || product.seller_name || "Unknown seller"}</p>
            <p>Seller city: {seller.city || "Not provided"}</p>
            <p>
              Seller rating: {product.seller_rating?.average
                ? `${product.seller_rating.average} / 5 (${product.seller_rating.count} reviews)`
                : "No ratings yet"}
            </p>
            <p>
              <span className={`online-dot ${seller.is_online ? "online" : "offline"}`} />
              {seller.is_online ? "Online" : "Offline"}
            </p>
          </div>

          {product.attributes && Object.keys(product.attributes).length > 0 && (
            <div className="product-attributes">
              <h3>Product Details</h3>
              {Object.entries(product.attributes).map(([key, value]) => (
                <p key={key}><strong>{key}:</strong> {String(value)}</p>
              ))}
            </div>
          )}

          <div className="product-rating">
            <strong>
              Product rating: {product.rating?.average
                ? `${product.rating.average} / 5 (${product.rating.count} reviews)`
                : "No ratings yet"}
            </strong>
          </div>

          <button
            type="button"
            onClick={() => {
              if (!localStorage.getItem("token")) {
                navigate("/login");
                return;
              }
              setShowContact(!showContact);
              setMessageStatus("");
            }}
          >
            Contact Seller
          </button>

          {showContact && (
            <form className="contact-seller-form" onSubmit={sendMessage}>
              <h3>Send a Message to Seller</h3>
              <textarea
                value={messageText}
                onChange={(e) => setMessageText(e.target.value)}
                placeholder="Hello, is this product still available?"
                rows="4"
                maxLength="2000"
                required
              />
              <button type="submit" disabled={sending}>
                {sending ? "Sending..." : "Send Message"}
              </button>
              <button type="button" className="secondary" onClick={() => setShowContact(false)}>
                Cancel
              </button>
            </form>
          )}

          {messageStatus && <p className="contact-message">{messageStatus}</p>}

          <button type="button" className="secondary" onClick={() => setShowReport((value) => !value)}>
            Report Product
          </button>
          {showReport && (
            <form className="contact-seller-form" onSubmit={submitReport}>
              <label htmlFor="report-reason">Reason</label>
              <select id="report-reason" value={reportReason} onChange={(e) => setReportReason(e.target.value)}>
                <option value="SCAM">Scam or fraud</option>
                <option value="PROHIBITED">Prohibited item</option>
                <option value="DUPLICATE">Duplicate listing</option>
                <option value="MISLEADING">Misleading information</option>
                <option value="OTHER">Other</option>
              </select>
              <textarea
                value={reportDetails}
                onChange={(e) => setReportDetails(e.target.value)}
                placeholder="Add any useful details (optional)"
                maxLength={1000}
              />
              <button type="submit">Submit Report</button>
            </form>
          )}
          {reportStatus && <p role="status">{reportStatus}</p>}
        </div>
      </div>

      {product.reviews?.length > 0 && (
        <section className="product-reviews">
          <h2>Recent Reviews</h2>
          {product.reviews.map((review) => (
            <article key={review.id} className="review-card">
              <strong>{review.reviewer_name} · {"★".repeat(review.rating)}</strong>
              {review.comment && <p>{review.comment}</p>}
              <small>{review.created_at ? new Date(review.created_at).toLocaleDateString("en-IN") : ""}</small>
            </article>
          ))}
        </section>
      )}

      {product.related_products?.length > 0 && (
        <section className="related-products">
          <h2>Similar Products</h2>
          <div className="products">
            {product.related_products.map((item) => (
              <article className="product" key={item.id}>
                <div className="product-image">
                  {productImage(item) && <img src={productImage(item)} alt={item.title} />}
                </div>
                <div className="product-body">
                  <h3>{item.title}</h3>
                  <p>₹{Number(item.price).toLocaleString("en-IN")}</p>
                  <button onClick={() => navigate(`/product/${item.id}`)}>View Product</button>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}
    </section>
  );
}

export default App;

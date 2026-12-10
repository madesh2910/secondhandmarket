
import React, { useEffect, useState, useRef } from "react";
import { Link, Routes, Route, useNavigate, useParams } from "react-router-dom";
import { io } from "socket.io-client";
import api from "./api";

const SOCKET_URL = import.meta.env.VITE_SOCKET_URL || "http://localhost:5000";

function productImage(product) {
  const first = product?.images?.[0];
  return (typeof first === "string" ? first : first?.image_url) || product?.image_url || "";
}

function productImages(product) {
  const images = (product?.images || [])
    .map((image) => typeof image === "string" ? image : image?.image_url)
    .filter(Boolean);
  return images.length ? images : product?.image_url ? [product.image_url] : [];
}

function availabilityLabel(status) {
  return ({
    ACTIVE: "Available",
    RESERVED: "Reserved",
    SOLD: "Sold"
  })[status] || status || "Available";
}

function Header({ user, logout, unreadCount }) {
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
            <Link to="/seller">Seller dashboard</Link>
            <Link to="/notifications">Notifications{unreadCount ? ` (${unreadCount})` : ""}</Link>
            {user.role === "ADMIN" && <Link to="/admin">Admin</Link>}
            <Link to="/profile">My Profile</Link>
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

function App() {
  const [user, setUser] = useState(null);
  const [products, setProducts] = useState([]);
  const [recentProducts, setRecentProducts] = useState([]);
  const [recentlyViewed, setRecentlyViewed] = useState([]);
  const [categories, setCategories] = useState([]);
  const [notice, setNotice] = useState("");
  const [unreadCount, setUnreadCount] = useState(0);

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
    if (!token) return;

    api.get("/profile")
      .then((res) => setUser(res.data.user))
      .catch(() => {
        localStorage.removeItem("token");
        setUser(null);
      });
  }, []);

  // Keep seller online while logged in
  useEffect(() => {
    if (!user) return;

    const heartbeat = () => {
      api.post("/presence/heartbeat").catch(() => {});
    };

    heartbeat();
    const timer = setInterval(heartbeat, 30000);

    return () => clearInterval(timer);
  }, [user]);

  useEffect(() => {
    if (!user) {
      setUnreadCount(0);
      return;
    }
    const refresh = () => api.get("/notifications")
      .then((res) => setUnreadCount(res.data.unread_count || 0))
      .catch((error) => console.error("Could not load notifications:", error));
    refresh();
    const timer = setInterval(refresh, 45000);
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

  // Load recently viewed products from this browser
  const loadRecentlyViewed = async () => {
    try {
      const saved = JSON.parse(localStorage.getItem("recentlyViewed") || "[]");
      const ids = Array.isArray(saved)
        ? saved.map(Number).filter((id) => Number.isInteger(id) && id > 0).slice(0, 8)
        : [];
      if (!ids.length) {
        setRecentlyViewed([]);
        return;
      }

      const res = await api.get("/products/recently-viewed", {
        params: { ids: ids.join(",") }
      });
      setRecentlyViewed(res.data.products || []);
    } catch (error) {
      console.error("Could not load recently viewed products:", error);
      setRecentlyViewed([]);
    }
  };

  useEffect(() => {
    load();
    loadRecentProducts();
    loadCategories();
    loadRecentlyViewed();
  }, []);

  useEffect(() => {
    const handleViewedProduct = (event) => {
      const product = event.detail;
      if (!product?.id) return;
      setRecentlyViewed((old) => [
        product,
        ...old.filter((item) => Number(item.id) !== Number(product.id))
      ].slice(0, 8));
    };
    window.addEventListener("product-viewed", handleViewedProduct);
    return () => window.removeEventListener("product-viewed", handleViewedProduct);
  }, []);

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
    let oldIds = [];
    try {
      const saved = JSON.parse(localStorage.getItem("recentlyViewed") || "[]");
      oldIds = Array.isArray(saved) ? saved : [];
    } catch (error) {
      console.warn("Could not read recently viewed products:", error);
    }
    const newIds = [Number(id), ...oldIds.filter((x) => Number(x) !== Number(id))].slice(0, 8);
    localStorage.setItem("recentlyViewed", JSON.stringify(newIds));
    const cached = [...products, ...recentProducts, ...recentlyViewed]
      .find((product) => Number(product.id) === Number(id));
    if (cached) {
      setRecentlyViewed((old) => [
        cached,
        ...old.filter((product) => Number(product.id) !== Number(id))
      ].slice(0, 8));
    }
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
            <p>
              <span className={`online-dot ${p.seller?.is_online ? "online" : "offline"}`} />
              {p.seller?.is_online ? "Online" : "Offline"}
            </p>
          </div>

          <button onClick={() => addWishlist(p.id)} disabled={p.status && p.status !== "ACTIVE"}>
            ♡ Wishlist
          </button>
          <button
            className="secondary"
            onClick={() => requestBuy(p.id)}
            disabled={p.status && p.status !== "ACTIVE"}
          >
            {p.status && p.status !== "ACTIVE" ? availabilityLabel(p.status) : "Request to Buy"}
          </button>
        </div>
      </article>
    );
  };

  return (
    <>
      <Header user={user} logout={logout} unreadCount={unreadCount} />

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

          <Route path="/orders" element={<Orders />} />
          <Route path="/profile" element={<Profile categories={categories} />} />
          <Route path="/seller" element={<SellerDashboard />} />
          <Route path="/notifications" element={<Notifications />} />
          <Route path="/admin" element={<AdminDashboard user={user} />} />
          <Route path="/product/:id" element={<ProductDetails />} />
          <Route path="/messages" element={<Messages />} />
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
  const [attributesText, setAttributesText] = useState("{}");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (categories.length && !categories.some((c) => c.name === f.category)) {
      setF((old) => ({ ...old, category: categories[0].name }));
    }
  }, [categories]);

  const change = (e) => setF({ ...f, [e.target.name]: e.target.value });

  const handleImages = (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    const allowed = ["image/jpeg", "image/png", "image/webp"];

    if (files.length > 5) {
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

    previews.forEach((url) => URL.revokeObjectURL(url));
    setImages(files);
    setPreviews(files.map((file) => URL.createObjectURL(file)));
    setErr("");
  };

  const removeImage = (index) => {
    URL.revokeObjectURL(previews[index]);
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
                onClick={() => removeImage(index)}
                aria-label={`Remove image ${index + 1}`}
              >
                Remove image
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

function Orders() {
  const [orders, setOrders] = useState([]);
  const [err, setErr] = useState("");
  const [busyOrder, setBusyOrder] = useState(null);
  const [reviewingOrder, setReviewingOrder] = useState(null);
  const [reviewRating, setReviewRating] = useState("5");
  const [reviewComment, setReviewComment] = useState("");

  const loadOrders = async () => {
    try {
      const res = await api.get("/orders");
      setOrders(res.data.orders || []);
      setErr("");
    } catch (e) {
      setErr(e.response?.data?.error || "Please log in");
    }
  };

  useEffect(() => { loadOrders(); }, []);

  const updateOrder = async (order, action, extra = {}) => {
    setBusyOrder(order.id);
    setErr("");
    try {
      await api.patch(`/orders/${order.id}`, { action, ...extra });
      await loadOrders();
    } catch (e) {
      setErr(e.response?.data?.error || "Could not update order.");
    } finally {
      setBusyOrder(null);
    }
  };

  const payForOrder = async (order) => {
    setBusyOrder(order.id);
    setErr("");
    try {
      const script = document.createElement("script");
      script.src = "https://checkout.razorpay.com/v1/checkout.js";
      script.async = true;
      await new Promise((resolve, reject) => {
        script.onload = resolve;
        script.onerror = reject;
        document.body.appendChild(script);
      });
      const response = await api.post("/payments/create-order", { order_id: order.id });
      const checkout = new window.Razorpay({
        key: response.data.key_id,
        amount: response.data.razorpay_order.amount,
        currency: response.data.razorpay_order.currency,
        name: "ReUse Market",
        description: order.product?.title || `Order #${order.id}`,
        order_id: response.data.razorpay_order.id,
        handler: async (payment) => {
          try {
            await api.post("/payments/verify", {
              order_id: order.id,
              razorpay_order_id: payment.razorpay_order_id,
              razorpay_payment_id: payment.razorpay_payment_id,
              razorpay_signature: payment.razorpay_signature
            });
            await loadOrders();
          } catch (e) {
            setErr(e.response?.data?.error || "Payment verification failed.");
          } finally {
            setBusyOrder(null);
          }
        },
        modal: { ondismiss: () => setBusyOrder(null) }
      });
      checkout.open();
    } catch (e) {
      setBusyOrder(null);
      setErr(e.response?.data?.error || "Could not start payment.");
    }
  };

  const submitReview = async (event, order) => {
    event.preventDefault();
    setBusyOrder(order.id);
    setErr("");
    try {
      await api.post(`/orders/${order.id}/reviews`, {
        rating: Number(reviewRating),
        comment: reviewComment
      });
      setReviewingOrder(null);
      setReviewComment("");
      await loadOrders();
    } catch (e) {
      setErr(e.response?.data?.error || "Could not submit review.");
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
            <span className={`order-status ${o.status.toLowerCase()}`}>{o.status}</span>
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
          <p>Payment: {o.payment_status}</p>
          {o.tracking_number && <p>Tracking: {o.tracking_number}</p>}
          {busyOrder === o.id ? <p>Updating order...</p> : (
            <div className="order-actions">
              {o.order_type === "purchase" && o.payment_status === "PENDING" &&
                o.status !== "CANCELLED" && (
                  <>
                    <button onClick={() => payForOrder(o)}>Pay securely</button>
                    <button className="secondary" onClick={() => updateOrder(o, "cancel")}>
                      Cancel order
                    </button>
                  </>
                )}
              {o.order_type === "sale" && o.status === "PLACED" && (
                <button onClick={() => updateOrder(o, "confirm")}>Confirm order</button>
              )}
              {o.order_type === "sale" && o.status === "CONFIRMED" && (
                <button onClick={() => {
                  const trackingNumber = window.prompt("Enter the shipment tracking number:");
                  if (trackingNumber?.trim()) {
                    updateOrder(o, "ship", { tracking_number: trackingNumber.trim() });
                  }
                }}>Mark shipped</button>
              )}
              {o.order_type === "sale" && o.status === "SHIPPED" && (
                <button onClick={() => updateOrder(o, "deliver")}>Mark delivered</button>
              )}
              {o.order_type === "purchase" && o.status === "DELIVERED" &&
                o.payment_status === "PAID" && (
                  <button className="secondary" onClick={() => setReviewingOrder(o.id)}>
                    Write seller review
                  </button>
                )}
            </div>
          )}
          {reviewingOrder === o.id && (
            <form className="review-form" onSubmit={(event) => submitReview(event, o)}>
              <label>Rating</label>
              <select value={reviewRating} onChange={(event) => setReviewRating(event.target.value)}>
                {[5, 4, 3, 2, 1].map((rating) => (
                  <option value={rating} key={rating}>{rating} stars</option>
                ))}
              </select>
              <textarea
                value={reviewComment}
                onChange={(event) => setReviewComment(event.target.value)}
                maxLength={1000}
                placeholder="Share your experience"
              />
              <button type="submit">Submit review</button>
              <button type="button" className="secondary" onClick={() => setReviewingOrder(null)}>
                Cancel
              </button>
            </form>
          )}
        </article>
      ))}
      {items.length === 0 && <p>No orders yet.</p>}
    </div>
  );

  if (err) return <p className="error">{err}</p>;

  return (
    <section>
      <h2>My Purchases</h2>
      {renderOrders(purchases)}
      <h2>My Sales</h2>
      {renderOrders(sales)}
    </section>
  );
}

function SellerDashboard() {
  const [dashboard, setDashboard] = useState(null);
  const [error, setError] = useState("");

  const load = () => api.get("/seller/dashboard")
    .then((response) => {
      setDashboard(response.data);
      setError("");
    })
    .catch((e) => setError(e.response?.data?.error || "Please log in to view your seller dashboard."));

  useEffect(() => { load(); }, []);

  const updateStatus = async (product, status) => {
    try {
      await api.patch(`/products/${product.id}/status`, { status });
      await load();
    } catch (e) {
      setError(e.response?.data?.error || "Could not update listing status.");
    }
  };

  if (error && !dashboard) return <p className="error">{error}</p>;
  if (!dashboard) return <p>Loading seller dashboard...</p>;

  return (
    <section className="panel wide">
      <h2>Seller Dashboard</h2>
      {error && <p className="error">{error}</p>}
      <div className="profile-stats">
        <div><strong>{dashboard.stats.total_listings}</strong><p>Total listings</p></div>
        <div><strong>{dashboard.stats.active_listings}</strong><p>Active listings</p></div>
        <div><strong>{dashboard.stats.reserved_listings}</strong><p>Reserved listings</p></div>
        <div><strong>{dashboard.stats.sold_listings}</strong><p>Sold listings</p></div>
        <div><strong>{dashboard.stats.total_views}</strong><p>Total product views</p></div>
        <div><strong>{dashboard.stats.total_sales}</strong><p>Paid sales</p></div>
        <div><strong>₹{Number(dashboard.stats.sales_revenue).toLocaleString("en-IN")}</strong><p>Sales revenue</p></div>
      </div>
      <h3>Active listings</h3>
      <div className="profile-items">
        {dashboard.products.map((product) => (
          <article className="profile-item" key={product.id}>
            {productImage(product) && <img src={productImage(product)} alt={product.title} />}
            <div>
              <h4>{product.title}</h4>
              <p>{product.status} · {product.view_count} views</p>
              {product.status === "ACTIVE" && (
                <button className="secondary" onClick={() => updateStatus(product, "RESERVED")}>
                  Mark reserved
                </button>
              )}
              {product.status === "RESERVED" && (
                <>
                  <button className="secondary" onClick={() => updateStatus(product, "ACTIVE")}>
                    Mark available
                  </button>
                  <button className="secondary" onClick={() => updateStatus(product, "SOLD")}>
                    Mark sold
                  </button>
                </>
              )}
            </div>
          </article>
        ))}
        {!dashboard.products.length && <p>You have no listings yet.</p>}
      </div>
      <h3>Sales history</h3>
      <p>{dashboard.orders.length} orders · status and tracking are available in <Link to="/orders">Orders</Link>.</p>
    </section>
  );
}

function Notifications() {
  const [notifications, setNotifications] = useState([]);
  const [error, setError] = useState("");

  const load = () => api.get("/notifications")
    .then((response) => setNotifications(response.data.notifications || []))
    .catch((e) => setError(e.response?.data?.error || "Please log in to view notifications."));

  useEffect(() => { load(); }, []);

  const markRead = async (notification) => {
    try {
      await api.patch(`/notifications/${notification.id}/read`);
      setNotifications((old) => old.map((item) =>
        item.id === notification.id ? { ...item, is_read: true } : item
      ));
    } catch (e) {
      setError(e.response?.data?.error || "Could not update notification.");
    }
  };

  const markAllRead = async () => {
    try {
      await api.patch("/notifications/read-all");
      setNotifications((old) => old.map((item) => ({ ...item, is_read: true })));
    } catch (e) {
      setError(e.response?.data?.error || "Could not update notifications.");
    }
  };

  return (
    <section className="panel wide">
      <h2>Notifications</h2>
      {error && <p className="error">{error}</p>}
      <button className="secondary" onClick={markAllRead}>Mark all as read</button>
      <div className="notification-list">
        {notifications.map((item) => (
          <article className={`notification-card ${item.is_read ? "read" : ""}`} key={item.id}>
            <p>{item.message}</p>
            <small>{new Date(item.created_at).toLocaleString("en-IN")}</small>
            {!item.is_read && <button className="small" onClick={() => markRead(item)}>Mark read</button>}
            {item.product_id && <Link to={`/product/${item.product_id}`}>View listing</Link>}
            {item.order_id && <Link to="/orders">View order</Link>}
          </article>
        ))}
        {!notifications.length && !error && <p>No notifications yet.</p>}
      </div>
    </section>
  );
}

function AdminDashboard({ user }) {
  const [data, setData] = useState({ users: [], products: [], reports: [], categories: [] });
  const [categoryName, setCategoryName] = useState("");
  const [error, setError] = useState("");

  const load = async () => {
    try {
      const responses = await Promise.all([
        api.get("/admin/users"),
        api.get("/admin/products"),
        api.get("/admin/reports"),
        api.get("/admin/categories")
      ]);
      setData({
        users: responses[0].data.users || [],
        products: responses[1].data.products || [],
        reports: responses[2].data.reports || [],
        categories: responses[3].data.categories || []
      });
      setError("");
    } catch (e) {
      setError(e.response?.data?.error || "Could not load admin dashboard.");
    }
  };

  useEffect(() => {
    if (user?.role === "ADMIN") load();
  }, [user]);

  const updateUser = async (account, changes) => {
    try {
      await api.patch(`/admin/users/${account.id}`, changes);
      await load();
    } catch (e) {
      setError(e.response?.data?.error || "Could not update user.");
    }
  };

  if (!user || user.role !== "ADMIN") {
    return <p className="error">Administrator access is required.</p>;
  }

  const changeReport = async (report, status) => {
    try {
      await api.patch(`/admin/reports/${report.id}`, { status });
      await load();
    } catch (e) {
      setError(e.response?.data?.error || "Could not update report.");
    }
  };

  const removeProduct = async (product) => {
    if (!window.confirm(`Remove "${product.title}" from the marketplace?`)) return;
    try {
      await api.delete(`/admin/products/${product.id}`);
      await load();
    } catch (e) {
      setError(e.response?.data?.error || "Could not remove product.");
    }
  };

  const createCategory = async (event) => {
    event.preventDefault();
    try {
      await api.post("/categories", { name: categoryName });
      setCategoryName("");
      await load();
    } catch (e) {
      setError(e.response?.data?.error || "Could not add category.");
    }
  };

  const toggleCategory = async (category) => {
    try {
      await api.put(`/categories/${category.id}`, { is_active: !category.is_active });
      await load();
    } catch (e) {
      setError(e.response?.data?.error || "Could not update category.");
    }
  };

  return (
    <section className="panel wide admin-dashboard">
      <h2>Admin Dashboard</h2>
      {error && <p className="error">{error}</p>}
      <div className="admin-section">
        <h3>User management ({data.users.length})</h3>
        {data.users.map((account) => (
          <article className="admin-row" key={account.id}>
            <span>{account.name} · {account.email} · {account.role} · {account.is_active ? "Active" : "Disabled"}</span>
            {account.id !== user.id && (
              <>
                <button className="small secondary" onClick={() => updateUser(
                  account, { role: account.role === "ADMIN" ? "USER" : "ADMIN" }
                )}>
                  {account.role === "ADMIN" ? "Remove admin" : "Make admin"}
                </button>
                <button className="small secondary" onClick={() => updateUser(
                  account, { is_active: !account.is_active }
                )}>
                  {account.is_active ? "Disable" : "Enable"}
                </button>
              </>
            )}
          </article>
        ))}
      </div>
      <div className="admin-section">
        <h3>Product management ({data.products.length})</h3>
        {data.products.map((product) => (
          <article className="admin-row" key={product.id}>
            <span>{product.title} · {product.status}{product.is_hidden ? " · Hidden" : ""}</span>
            {!product.is_hidden && (
              <button className="small secondary" onClick={() => removeProduct(product)}>
                Remove listing
              </button>
            )}
          </article>
        ))}
      </div>
      <div className="admin-section">
        <h3>Category management</h3>
        <form className="toolbar" onSubmit={createCategory}>
          <input value={categoryName} onChange={(event) => setCategoryName(event.target.value)} placeholder="New category name" required />
          <button type="submit">Add category</button>
        </form>
        {data.categories.map((category) => (
          <article className="admin-row" key={category.id}>
            <span>{category.name} · {category.is_active ? "Active" : "Inactive"}</span>
            <button className="small secondary" onClick={() => toggleCategory(category)}>
              {category.is_active ? "Deactivate" : "Activate"}
            </button>
          </article>
        ))}
      </div>
      <div className="admin-section">
        <h3>Reported products ({data.reports.length})</h3>
        {data.reports.map((report) => (
          <article className="admin-row report-row" key={report.id}>
            <span>
              <strong>{report.product_title}</strong> · {report.reason} · {report.status}
              <br />{report.details || "No additional details"}
            </span>
            <select value={report.status} onChange={(event) => changeReport(report, event.target.value)}>
              {["OPEN", "REVIEWED", "RESOLVED", "DISMISSED"].map((status) => (
                <option key={status} value={status}>{status}</option>
              ))}
            </select>
          </article>
        ))}
        {!data.reports.length && <p>No product reports.</p>}
      </div>
    </section>
  );
}

function Profile({ categories }) {
  const [profile, setProfile] = useState(null);
  const [showEdit, setShowEdit] = useState(false);
  const [editingProduct, setEditingProduct] = useState(null);
  const [editImages, setEditImages] = useState([]);
  const [editPreviews, setEditPreviews] = useState([]);
  const [removedImages, setRemovedImages] = useState([]);
  const [editAttributesText, setEditAttributesText] = useState("{}");
  const [statusUpdating, setStatusUpdating] = useState(null);

  const [form, setForm] = useState({ name: "", phone: "", city: "" });
  const [editForm, setEditForm] = useState({
    title: "", description: "", category: "", price: "", city: "", item_condition: "GOOD"
  });

  const [message, setMessage] = useState("");
  const [err, setErr] = useState("");
  const editFormRef = useRef(null);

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
    setEditingProduct(product.id);
    editPreviews.forEach((url) => URL.revokeObjectURL(url));
    setEditImages([]);
    setEditPreviews([]);
    setRemovedImages([]);
    setEditForm({
      title: product.title || "",
      description: product.description || "",
      category: product.category || "",
      price: product.price || "",
      city: product.city || "",
      item_condition: product.item_condition || "GOOD"
    });
    setEditAttributesText(JSON.stringify(product.attributes || {}, null, 2));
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
      const formData = new FormData();
      Object.entries(editForm).forEach(([key, value]) => formData.append(key, value));
      let attributes;
      try {
        attributes = JSON.parse(editAttributesText || "{}");
        if (!attributes || Array.isArray(attributes) || typeof attributes !== "object") {
          throw new Error("Attributes must be an object");
        }
      } catch {
        setErr("Product attributes must be valid JSON.");
        return;
      }
      formData.append("attributes", JSON.stringify(attributes));
      formData.append("remove_image_ids", JSON.stringify(
        removedImages.filter((image) => image.id).map((image) => image.id)
      ));
      formData.append("remove_image_urls", JSON.stringify(
        removedImages.filter((image) => !image.id).map((image) => image.url)
      ));
      editImages.forEach((file) => formData.append("images", file));
      const res = await api.put(`/products/${editingProduct}`, formData);

      setProfile((old) => ({
        ...old,
        selling_products: old.selling_products.map((p) =>
          p.id === editingProduct ? res.data.product : p
        )
      }));

      setEditingProduct(null);
      editPreviews.forEach((url) => URL.revokeObjectURL(url));
      setEditImages([]);
      setEditPreviews([]);
      setMessage("Product updated successfully!");
    } catch (e) {
      setErr(e.response?.data?.error || "Could not update product.");
    }
  };

  const handleEditImages = (event, product) => {
    const files = Array.from(event.target.files || []);
    event.target.value = "";
    const retainedCount = productImages(product).length -
      removedImages.length + files.length;
    if (retainedCount > 5) {
      setErr("A listing can have a maximum of 5 images.");
      return;
    }
    if (files.some((file) => !["image/jpeg", "image/png", "image/webp"].includes(file.type))) {
      setErr("Please select JPG, PNG or WEBP images only.");
      return;
    }
    if (files.some((file) => file.size > 5 * 1024 * 1024)) {
      setErr("Each image must be 5 MB or smaller.");
      return;
    }
    editPreviews.forEach((url) => URL.revokeObjectURL(url));
    setEditImages(files);
    setEditPreviews(files.map((file) => URL.createObjectURL(file)));
    setErr("");
  };

  const updateListingStatus = async (product, status) => {
    setStatusUpdating(product.id);
    setErr("");
    try {
      const response = await api.patch(`/products/${product.id}/status`, { status });
      setProfile((old) => ({
        ...old,
        selling_products: old.selling_products.map((item) =>
          item.id === product.id ? response.data.product : item
        )
      }));
      setMessage(`Listing marked ${status.toLowerCase()}.`);
    } catch (statusError) {
      setErr(statusError.response?.data?.error || "Could not update listing status.");
    } finally {
      setStatusUpdating(null);
    }
  };

  const handleDelete = async (product) => {
    if (!window.confirm("Are you sure you want to delete this listing?")) return;

    setMessage("");
    setErr("");

    try {
      await api.delete(`/products/${product.id}`);
      setProfile((old) => ({
        ...old,
        selling_products: old.selling_products.filter((p) => p.id !== product.id),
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
      <h2>My Profile</h2>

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
        <div><strong>{stats.total_product_views || 0}</strong><p>Total Product Views</p></div>
        <div><strong>{stats.products_bought || 0}</strong><p>Products Bought</p></div>
        <div><strong>{stats.completed_sales || 0}</strong><p>Paid Sales</p></div>
        <div><strong>₹{Number(stats.sales_revenue || 0).toLocaleString("en-IN")}</strong><p>Sales Revenue</p></div>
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
            {categories.map((category) => (
              <option key={category.id || category.name} value={category.name}>{category.name}</option>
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

          <label>Product attributes (JSON)</label>
          <textarea
            value={editAttributesText}
            onChange={(e) => setEditAttributesText(e.target.value)}
            rows="4"
          />

          <label>Current product images</label>
          <div className="image-preview-list">
            {productImages(profile.selling_products.find((item) => item.id === editingProduct)).map((url, index) => {
              const image = profile.selling_products
                .find((item) => item.id === editingProduct)?.images?.[index];
              const imageId = typeof image === "object" ? image.id : null;
              const isRemoved = removedImages.some((item) =>
                imageId ? item.id === imageId : item.url === url
              );
              return (
                <div className={`image-preview ${isRemoved ? "removed" : ""}`} key={`${url}-${index}`}>
                  <img src={url} alt={`Listing image ${index + 1}`} />
                  <button
                    type="button"
                    className="remove-image"
                    onClick={() => setRemovedImages((old) => isRemoved
                      ? old.filter((item) => imageId ? item.id !== imageId : item.url !== url)
                      : [...old, imageId ? { id: imageId } : { url }])}
                  >
                    {isRemoved ? "Keep image" : "Remove image"}
                  </button>
                </div>
              );
            })}
          </div>
          <label htmlFor="edit-product-images">Add or replace images (maximum 5 total)</label>
          <input
            id="edit-product-images"
            type="file"
            accept="image/jpeg,image/png,image/webp"
            multiple
            onChange={(event) => handleEditImages(
              event,
              profile.selling_products.find((item) => item.id === editingProduct)
            )}
          />
          <div className="image-preview-list">
            {editPreviews.map((url, index) => (
              <div className="image-preview" key={url}>
                <img src={url} alt={`New listing image ${index + 1}`} />
              </div>
            ))}
          </div>

          <button type="submit">Save Product</button>
          <button type="button" className="secondary" onClick={() => {
            editPreviews.forEach((url) => URL.revokeObjectURL(url));
            setEditingProduct(null);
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
              <p>Status: {product.status}</p>
              <p>Views: {product.view_count || 0}</p>

              {product.status === "ACTIVE" && (
                <>
                  <button className="secondary" onClick={() => startEditing(product)}>Edit Listing</button>
                  <button className="secondary" onClick={() => handleDelete(product)}>Delete Listing</button>
                </>
              )}
              {product.status === "ACTIVE" && (
                <button
                  className="secondary"
                  disabled={statusUpdating === product.id}
                  onClick={() => updateListingStatus(product, "RESERVED")}
                >
                  {statusUpdating === product.id ? "Updating..." : "Mark Reserved"}
                </button>
              )}
              {product.status === "RESERVED" && (
                <>
                  <button className="secondary" onClick={() => updateListingStatus(product, "ACTIVE")}>
                    Mark Available
                  </button>
                  <button className="secondary" onClick={() => updateListingStatus(product, "SOLD")}>
                    Mark Sold
                  </button>
                </>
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
  const [reportReason, setReportReason] = useState("SCAM");
  const [reportDetails, setReportDetails] = useState("");
  const [reportStatus, setReportStatus] = useState("");

  useEffect(() => {
    setProduct(null);
    setError("");

    api.get(`/products/${id}`)
      .then((res) => {
        const data = res.data.product || res.data;
        setProduct(data);
        setActiveImage(productImages(data)[0] || "");
        try {
          const stored = JSON.parse(localStorage.getItem("recentlyViewed") || "[]");
          const oldIds = Array.isArray(stored) ? stored : [];
          localStorage.setItem("recentlyViewed", JSON.stringify([
            Number(data.id),
            ...oldIds.filter((item) => Number(item) !== Number(data.id))
          ].slice(0, 8)));
        } catch (storageError) {
          console.warn("Could not save recently viewed product:", storageError);
        }
        window.dispatchEvent(new CustomEvent("product-viewed", { detail: data }));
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

  if (error) return <p className="error">{error}</p>;
  if (!product) return <p>Loading product details...</p>;

  const images = productImages(product);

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
          <p className={`status-badge ${(product.status || "ACTIVE").toLowerCase()}`}>
            {availabilityLabel(product.status)}
          </p>

          <div className="product-views">
            <span>👁</span>
            <strong>{product.view_count || 0} views</strong>
          </div>

          <div className="seller-info">
            <strong>Seller Information</strong>
            <p>Seller: {seller.name || product.seller_name || "Unknown seller"}</p>
            <p>Listing location: {product.city || "Not provided"}</p>
            {seller.city && seller.city !== product.city && <p>Seller city: {seller.city}</p>}
            <p>
              Seller rating: {seller.rating
                ? `${seller.rating} / 5 (${seller.review_count} reviews)`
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

          <button
            type="button"
            className="secondary"
            onClick={() => {
              if (!localStorage.getItem("token")) {
                navigate("/login");
                return;
              }
              setShowReport(!showReport);
              setReportStatus("");
            }}
          >
            Report Product
          </button>

          {showReport && (
            <form
              className="contact-seller-form"
              onSubmit={async (event) => {
                event.preventDefault();
                try {
                  const response = await api.post(`/products/${id}/reports`, {
                    reason: reportReason,
                    details: reportDetails
                  });
                  setReportStatus(`Report submitted (#${response.data.report.id}).`);
                  setShowReport(false);
                } catch (reportError) {
                  setReportStatus(
                    reportError.response?.data?.error || "Could not submit report."
                  );
                }
              }}
            >
              <label htmlFor="report-reason">Reason</label>
              <select
                id="report-reason"
                value={reportReason}
                onChange={(event) => setReportReason(event.target.value)}
              >
                <option value="SCAM">Potential scam</option>
                <option value="PROHIBITED">Prohibited item</option>
                <option value="MISLEADING">Misleading listing</option>
                <option value="DUPLICATE">Duplicate listing</option>
                <option value="OTHER">Other</option>
              </select>
              <textarea
                value={reportDetails}
                onChange={(event) => setReportDetails(event.target.value)}
                maxLength={1000}
                placeholder="Add details (optional)"
              />
              <button type="submit">Submit Report</button>
              <button type="button" className="secondary" onClick={() => setShowReport(false)}>
                Cancel
              </button>
            </form>
          )}
          {reportStatus && <p className="notice">{reportStatus}</p>}
        </div>
      </div>

      {product.reviews?.length > 0 && (
        <section className="reviews-section">
          <h2>Reviews ({product.review_count})</h2>
          <p>Average rating: {product.rating} / 5</p>
          {product.reviews.map((review) => (
            <article className="review-card" key={review.id}>
              <strong>{review.reviewer_name} · {"★".repeat(review.rating)}</strong>
              <p>{review.comment || "No written feedback."}</p>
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

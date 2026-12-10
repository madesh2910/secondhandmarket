# API documentation

Base URL: `http://localhost:5000/api`. Protected routes require
`Authorization: Bearer <access_token>`.

## Authentication and presence
- `POST /auth/register` JSON `{name,email,password,city?,phone?}`
- `POST /auth/login` JSON `{email,password}`
- `GET /auth/me` (JWT)
- `POST /presence/heartbeat` (JWT); online status expires after 90 seconds

## Products and categories
- `GET /products?q=&category=&city=&seller=&min_price=&max_price=&sort=`
  - Sort values: `newest`, `price_low`, `price_high`, `popular`, `relevance`
- `GET /products/recent`, `GET /products/recently-viewed?ids=1,2`
- `GET /products/<id>` includes similar products, image gallery, attributes, and ratings
- `POST /products` (JWT, multipart; up to 5 JPG, PNG, or WEBP images)
- `PUT /products/<id>` (JWT, owner only; fields can be multipart or JSON)
  - Multipart image fields may include repeated `images`, JSON `remove_image_ids`,
    and JSON `remove_image_urls`.
- `PATCH /products/<id>/status` JSON `{status: "ACTIVE"|"RESERVED"|"SOLD"}` (JWT, owner)
- `DELETE /products/<id>` (JWT, owner; active listings only)
- `POST /products/<id>/reports` JSON `{reason,details?}` (JWT)
- `GET /categories`
- Admin category management: `GET/POST /admin/categories`, `PUT/DELETE /categories/<id>`

## Wishlist and notifications
- `GET /wishlist`, `POST /wishlist/<product_id>`, `DELETE /wishlist/<product_id>` (JWT)
- `GET /notifications`, `PATCH /notifications/<id>/read`,
  `PATCH /notifications/read-all` (JWT)

## Orders, reviews, and payments
- `POST /orders` JSON `{product_id}`; `GET /orders` (JWT)
- `PATCH /orders/<id>` JSON `{action:"confirm"|"ship"|"deliver"|"cancel",tracking_number?}`
- `POST /orders/<id>/reviews` JSON `{rating:1..5,comment?}` (buyer, paid and delivered)
- `POST /payments/create-order` JSON `{order_id}` (JWT)
- `POST /payments/verify` JSON
  `{order_id,razorpay_order_id,razorpay_payment_id,razorpay_signature}` (JWT)
- `POST /payments/webhook` (provider callback; verifies `X-Razorpay-Signature`
  using `RAZORPAY_WEBHOOK_SECRET`; processes captured and failed payment events)
- `GET /sellers/<id>/reviews`

Payment verification checks Razorpay's HMAC signature and verifies the captured
payment amount, currency, and provider order ID before marking an order paid.
Webhook callbacks are independently HMAC-verified against the raw request body.

## Seller and admin tools
- `GET /seller/dashboard` (JWT; current seller statistics, listings, and sales)
- Admin-only `/admin/users`, `/admin/users/<id>`, `/admin/products`,
  `/admin/products/<id>`, `/admin/reports`, and `/admin/reports/<id>`

## Messages and uploads
- `POST /products/<id>/messages` JSON `{message,receiver_id?}` (JWT)
- `GET /messages`, `GET /messages/<product_id>/<other_user_id>` (JWT)
- Socket.IO events: authenticated `connect` using `auth.token`, then
  `send_message` with `{token,product_id,receiver_id,message}`; clients receive
  `new_message`.
- `POST /uploads/image` multipart field `image` (JWT)

## Health
- `GET /health`

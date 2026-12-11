# API documentation
Base URL: `http://localhost:5000/api`

Auth:
- POST `/auth/register` JSON `{name,email,password,city?,phone?}`
- POST `/auth/login` JSON `{email,password}`
- GET `/auth/me` (JWT)

Products:
- GET `/products?q=&category=&city=&min_price=&max_price=&seller=&sort=`
- GET `/products/recent?ids=1,2,3` (recently viewed lookup without incrementing views)
- GET `/products/<id>`
- POST `/products` (JWT)
- PUT `/products/<id>` (JWT, owner only; supports image additions/removals and availability)
- DELETE `/products/<id>` (JWT, owner only; soft-hides the listing)
- POST `/products/<id>/restore` (JWT, owner only)
- POST `/products/<id>/reports` (JWT)

Wishlist:
- GET `/wishlist` (JWT)
- POST `/wishlist/<product_id>` (JWT)
- DELETE `/wishlist/<product_id>` (JWT)

Orders:
- POST `/orders` JSON `{product_id}` (JWT)
- GET `/orders` (JWT; buyer or seller)
- PATCH `/orders/<id>/status` JSON `{order_status, tracking_number?}` (JWT; seller only)
- POST `/orders/<id>/cancel` (JWT; buyer or seller, before shipment and payment)
- POST `/orders/<id>/reviews` JSON `{rating, comment?}` (JWT; verified delivered buyer only)

Uploads and payments:
- POST `/uploads/image` multipart field `image` or repeated `images` (JWT)
- POST `/payments/create-order` JSON `{order_id}` (JWT)
- POST `/payments/verify` JSON `{order_id, razorpay_payment_id, razorpay_signature}` (JWT)

Notifications:
- GET `/notifications` (JWT)
- PATCH `/notifications/<id>` (JWT; owner only)
- POST `/notifications/read-all` (JWT)

Administration (JWT; administrator role required):
- GET `/admin/dashboard`, `/admin/users`, `/admin/products`, `/admin/categories`, `/admin/reports`, `/admin/orders`
- PATCH `/admin/users/<id>`, `/admin/products/<id>`, `/admin/reports/<id>`

The first administrator must be promoted from the backend using
`python manage_admin.py promote <registered-email>`.

Send `Authorization: Bearer <access_token>` on protected routes.

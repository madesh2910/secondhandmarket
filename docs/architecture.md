# Architecture

React SPA -> Axios REST requests -> Flask API -> SQLAlchemy -> MySQL.
JWT bearer tokens protect user-specific endpoints. Cloudinary stores uploaded product images and returns HTTPS URLs. Razorpay checkout is verified server-side against the payment signature and captured payment record. Flask-SocketIO handles authenticated real-time chat events.

## Main entities
- User: buyer, seller, or admin account with an online heartbeat and active flag.
- Product: listing owned by a seller; ACTIVE, RESERVED, SOLD, with ordered images, category, structured attributes, view count, and moderation visibility.
- Category: managed active/inactive catalog values.
- Wishlist: user/product association.
- Order: buyer, seller, product, fulfillment status, payment status, and shipment tracking.
- Message: chat message record.
- Review: buyer rating for a seller following a paid, delivered order.
- ProductReport: user-submitted moderation report with an admin review status.
- Notification: per-user message, order, wishlist, and review activity.

## Security decisions
Passwords are hashed with Werkzeug. The backend derives the user identity from JWT, never from a client-supplied seller/buyer ID. Admin access is checked against the database. Uploaded images are limited by size, extension, and file signature. The server reads product price from MySQL when creating an order and verifies Razorpay signatures plus captured amount/currency before marking an order paid. Admin product removal hides listings instead of destroying order history.

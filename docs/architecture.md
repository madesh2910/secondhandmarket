# Architecture

React SPA -> Axios REST requests -> Flask API -> SQLAlchemy -> MySQL.
JWT bearer tokens protect user-specific endpoints. Cloudinary stores uploaded product images and returns HTTPS URLs. Razorpay test mode creates payment orders. Flask-SocketIO is included as the real-time transport foundation.

## Main entities
- User: buyer, seller, or admin account.
- Product: listing owned by a seller; ACTIVE, RESERVED, SOLD.
- Wishlist: user/product association.
- Order: buyer, seller, product, amount and payment status.
- Message: chat message record.

## Security decisions
Passwords are hashed with Werkzeug. The backend derives the user identity from JWT, never from a client-supplied seller/buyer ID. The server reads product price from MySQL when creating an order. Never trust a client-side payment-success message; verify Razorpay signatures and webhooks on the server before marking an order PAID.

# Database documentation

Run `database/schema.sql` after manually selecting the `secondhand_marketplace`
MySQL schema. For an existing installation, back up first and apply
`database/migrations/2026_marketplace_features.sql` once.

## Tables
- `users`: account, role, active state, and last-seen timestamp.
- `categories`: active/inactive category catalog.
- `products`: listing details, condition, availability, JSON attributes, view count,
  and moderation visibility.
- `product_images`: ordered gallery images for listings.
- `wishlists`: unique user/product saves.
- `orders`: purchase history, fulfillment status, payment status, provider order/payment
  IDs, and tracking number.
- `messages`: persistent user-to-user product conversations.
- `reviews`: one buyer rating per order after a paid order is delivered.
- `product_reports`: user reports and their admin moderation state.
- `notifications`: per-user message, order, wishlist, review, and payment activity.

Indexes support listing filters, ordered galleries, conversations, seller reviews,
notifications, and order history. Admin removals hide listings rather than deleting
products that have order or moderation history.

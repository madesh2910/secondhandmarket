# Database documentation
For a new installation, select the `secondhand_marketplace` schema and run
`database/schema.sql`. Do not rerun this fresh-install file to upgrade a database.
For an existing database, stop the Flask API, back it up and run
`python migrate_features.py` from `backend/`. The migration introspects the current
schema, adds only missing columns/tables, and is safe to rerun. It does not update,
delete, or replace existing rows; new columns receive schema defaults.

Tables:
- `users`: accounts, roles, active state and presence timestamps.
- `categories`: managed category names and activation state.
- `products`: listings, structured attributes, visibility, availability and view counts.
- `product_images`: ordered gallery images for a listing.
- `wishlists`: user/product saves.
- `orders`: purchase requests, order lifecycle, tracking and payment verification.
- `messages`: persistent buyer/seller conversations.
- `reviews`: verified buyer ratings for products and sellers.
- `product_reports`: user-submitted moderation reports.
- `notifications`: persisted order, message, wishlist and moderation notifications.

Product removal uses a visibility flag to preserve historical references.
`database/queries.sql` contains example browse, filter, seller inventory and
order-history queries.

-- Browse active products
SELECT p.*, u.name AS seller_name
FROM products p JOIN users u ON u.id = p.seller_id
WHERE p.status = 'ACTIVE'
ORDER BY p.created_at DESC;

-- Filter by category, city and maximum price
SELECT * FROM products
WHERE status = 'ACTIVE'
  AND (:category IS NULL OR category = :category)
  AND (:city IS NULL OR city = :city)
  AND (:max_price IS NULL OR price <= :max_price)
ORDER BY created_at DESC;

-- Seller inventory
SELECT * FROM products WHERE seller_id = :seller_id ORDER BY created_at DESC;

-- Buyer's order history
SELECT o.*, p.title FROM orders o
JOIN products p ON p.id = o.product_id
WHERE o.buyer_id = :buyer_id ORDER BY o.created_at DESC;

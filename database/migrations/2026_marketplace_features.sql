-- Back up the database before applying this migration.
-- Run against an existing secondhand_marketplace schema.

ALTER TABLE users
  ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT TRUE,
  ADD COLUMN last_seen DATETIME NULL;

CREATE TABLE IF NOT EXISTS categories (
  id BIGINT PRIMARY KEY AUTO_INCREMENT,
  name VARCHAR(100) NOT NULL UNIQUE,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE products
  ADD COLUMN attributes JSON NULL,
  ADD COLUMN view_count INT NOT NULL DEFAULT 0,
  ADD COLUMN is_hidden BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS product_images (
  id BIGINT PRIMARY KEY AUTO_INCREMENT,
  product_id BIGINT NOT NULL,
  image_url VARCHAR(1000) NOT NULL,
  sort_order INT NOT NULL DEFAULT 0,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_product_images_product FOREIGN KEY (product_id)
    REFERENCES products(id) ON DELETE CASCADE,
  INDEX idx_product_images_order (product_id, sort_order)
);

ALTER TABLE orders
  ADD COLUMN order_status ENUM('PLACED','CONFIRMED','SHIPPED','DELIVERED','CANCELLED')
    NOT NULL DEFAULT 'PLACED',
  ADD COLUMN payment_status ENUM('PENDING','PAID','FAILED','REFUNDED')
    NOT NULL DEFAULT 'PENDING',
  ADD COLUMN tracking_number VARCHAR(120),
  ADD COLUMN payment_id VARCHAR(120);

UPDATE orders
SET payment_status = CASE WHEN status = 'PAID' THEN 'PAID' ELSE 'PENDING' END,
    order_status = CASE WHEN status = 'CANCELLED' THEN 'CANCELLED' ELSE 'PLACED' END;

CREATE TABLE IF NOT EXISTS reviews (
  id BIGINT PRIMARY KEY AUTO_INCREMENT,
  order_id BIGINT NOT NULL,
  product_id BIGINT NOT NULL,
  reviewer_id BIGINT NOT NULL,
  seller_id BIGINT NOT NULL,
  rating TINYINT NOT NULL,
  comment VARCHAR(1000) NOT NULL DEFAULT '',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT uq_review_order_reviewer UNIQUE (order_id, reviewer_id),
  FOREIGN KEY (order_id) REFERENCES orders(id),
  FOREIGN KEY (product_id) REFERENCES products(id),
  FOREIGN KEY (reviewer_id) REFERENCES users(id),
  FOREIGN KEY (seller_id) REFERENCES users(id),
  INDEX idx_reviews_seller (seller_id, created_at),
  CHECK (rating BETWEEN 1 AND 5)
);

CREATE TABLE IF NOT EXISTS product_reports (
  id BIGINT PRIMARY KEY AUTO_INCREMENT,
  product_id BIGINT NOT NULL,
  reporter_id BIGINT NOT NULL,
  reason VARCHAR(80) NOT NULL,
  details VARCHAR(1000) NOT NULL DEFAULT '',
  status ENUM('OPEN','REVIEWED','RESOLVED','DISMISSED') NOT NULL DEFAULT 'OPEN',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (product_id) REFERENCES products(id),
  FOREIGN KEY (reporter_id) REFERENCES users(id),
  INDEX idx_reports_status (status, created_at)
);

CREATE TABLE IF NOT EXISTS notifications (
  id BIGINT PRIMARY KEY AUTO_INCREMENT,
  user_id BIGINT NOT NULL,
  kind VARCHAR(40) NOT NULL,
  message VARCHAR(500) NOT NULL,
  product_id BIGINT NULL,
  order_id BIGINT NULL,
  is_read BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (product_id) REFERENCES products(id),
  FOREIGN KEY (order_id) REFERENCES orders(id),
  INDEX idx_notifications_user (user_id, is_read, created_at)
);

INSERT IGNORE INTO categories (name) VALUES
  ('Electronics'),
  ('Home & Furniture'),
  ('Books'),
  ('Sports & Outdoors'),
  ('Fashion & Accessories'),
  ('Appliances'),
  ('Toys & Games'),
  ('Vehicles'),
  ('Other');

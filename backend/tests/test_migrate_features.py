from sqlalchemy import inspect, text

from app import create_app
from extensions import db
from migrate_features import upgrade_schema


def test_upgrade_adds_missing_columns_and_tables_without_changing_legacy_rows():
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "JWT_SECRET_KEY": "test-signing-key-that-is-at-least-32-bytes",
        "CORS_ORIGINS": "*"
    })

    with app.app_context():
        db.session.execute(text(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
            "email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, "
            "phone TEXT, city TEXT, role TEXT NOT NULL, created_at DATETIME)"
        ))
        db.session.execute(text(
            "CREATE TABLE products (id INTEGER PRIMARY KEY, seller_id INTEGER NOT NULL, "
            "title TEXT NOT NULL, description TEXT NOT NULL, category TEXT NOT NULL, "
            "item_condition TEXT NOT NULL, price NUMERIC NOT NULL, city TEXT NOT NULL, "
            "image_url TEXT, status TEXT NOT NULL, created_at DATETIME, updated_at DATETIME)"
        ))
        db.session.execute(text(
            "CREATE TABLE orders (id INTEGER PRIMARY KEY, buyer_id INTEGER NOT NULL, "
            "seller_id INTEGER NOT NULL, product_id INTEGER NOT NULL, amount NUMERIC NOT NULL, "
            "status TEXT NOT NULL, payment_provider TEXT, payment_reference TEXT, created_at DATETIME)"
        ))
        db.session.execute(text(
            "INSERT INTO users (id,name,email,password_hash,role) "
            "VALUES (1,'Seller','seller@example.test','hash','USER'), "
            "(2,'Buyer','buyer@example.test','hash','USER')"
        ))
        db.session.execute(text(
            "INSERT INTO products "
            "(id,seller_id,title,description,category,item_condition,price,city,status) "
            "VALUES (1,1,'Used bike','Original listing','Vehicles','GOOD',100,'Pune','RESERVED')"
        ))
        db.session.execute(text(
            "INSERT INTO orders (id,buyer_id,seller_id,product_id,amount,status) "
            "VALUES (1,2,1,1,100,'PENDING')"
        ))
        db.session.commit()

        upgrade_schema()
        upgrade_schema()

        inspector = inspect(db.engine)
        assert {"last_seen", "is_active"} <= {
            column["name"] for column in inspector.get_columns("users")
        }
        assert {"attributes", "view_count", "is_hidden"} <= {
            column["name"] for column in inspector.get_columns("products")
        }
        assert {"order_status", "payment_status", "tracking_number", "payment_id"} <= {
            column["name"] for column in inspector.get_columns("orders")
        }
        assert all(inspector.has_table(table) for table in (
            "categories", "product_images", "reviews",
            "product_reports", "notifications"
        ))
        assert db.session.execute(
            text("SELECT title, status FROM products WHERE id=1")
        ).one() == ("Used bike", "RESERVED")
        assert db.session.execute(
            text("SELECT status, order_status, payment_status FROM orders WHERE id=1")
        ).one() == ("PENDING", "PLACED", "PENDING")

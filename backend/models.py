
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
from extensions import db

ID_TYPE = db.BigInteger().with_variant(db.Integer, "sqlite")


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(ID_TYPE, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(190), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    phone = db.Column(db.String(30))
    city = db.Column(db.String(100))
    role = db.Column(db.Enum("USER", "ADMIN"), nullable=False, default="USER")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_seen = db.Column(db.DateTime, nullable=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_online(self):
        if not self.last_seen:
            return False
        return datetime.utcnow() - self.last_seen <= timedelta(seconds=90)

    def public(self):
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "city": self.city,
            "role": self.role,
            "is_active": self.is_active,
            "phone": self.phone,
            "is_online": self.is_online
        }


class Category(db.Model):
    __tablename__ = "categories"

    id = db.Column(ID_TYPE, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def public(self):
        return {
            "id": self.id,
            "name": self.name,
            "is_active": self.is_active
        }


class Product(db.Model):
    __tablename__ = "products"

    id = db.Column(ID_TYPE, primary_key=True)
    seller_id = db.Column(
        db.BigInteger,
        db.ForeignKey("users.id"),
        nullable=False
    )
    title = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(100), nullable=False)
    item_condition = db.Column(
        db.Enum("LIKE_NEW", "GOOD", "FAIR"),
        nullable=False
    )
    price = db.Column(db.Numeric(12, 2), nullable=False)
    city = db.Column(db.String(100), nullable=False)
    image_url = db.Column(db.String(1000))
    attributes = db.Column(db.JSON, nullable=True)

    view_count = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default="0"
    )

    status = db.Column(
        db.Enum("ACTIVE", "RESERVED", "SOLD"),
        default="ACTIVE",
        nullable=False
    )
    is_hidden = db.Column(db.Boolean, nullable=False, default=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    seller = db.relationship("User", foreign_keys=[seller_id])

    images = db.relationship(
        "ProductImage",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductImage.sort_order"
    )

    def public(self):
        image_list = [
            {
                "id": image.id,
                "image_url": image.image_url,
                "sort_order": image.sort_order
            }
            for image in self.images
        ]

        if self.image_url and not any(
            image["image_url"] == self.image_url for image in image_list
        ):
            image_list.insert(0, {
                "id": None,
                "image_url": self.image_url,
                "sort_order": -1
            })

        return {
            "id": self.id,
            "seller_id": self.seller_id,
            "seller_name": self.seller.name if self.seller else "Unknown",
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "item_condition": self.item_condition,
            "price": float(self.price),
            "city": self.city,
            "image_url": self.image_url,
            "images": image_list,
            "attributes": self.attributes or {},
            "status": self.status,
            "is_hidden": self.is_hidden,
            "view_count": self.view_count or 0,
            "created_at": (
                self.created_at.isoformat()
                if self.created_at else None
            )
        }


class ProductImage(db.Model):
    __tablename__ = "product_images"

    id = db.Column(ID_TYPE, primary_key=True)
    product_id = db.Column(
        db.BigInteger,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False
    )
    image_url = db.Column(db.String(1000), nullable=False)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    product = db.relationship("Product", back_populates="images")


class Wishlist(db.Model):
    __tablename__ = "wishlists"

    id = db.Column(ID_TYPE, primary_key=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey("users.id"), nullable=False)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Order(db.Model):
    __tablename__ = "orders"

    id = db.Column(ID_TYPE, primary_key=True)
    buyer_id = db.Column(db.BigInteger, db.ForeignKey("users.id"), nullable=False)
    seller_id = db.Column(db.BigInteger, db.ForeignKey("users.id"), nullable=False)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    status = db.Column(db.Enum("PENDING", "PAID", "CANCELLED"), default="PENDING")
    order_status = db.Column(
        db.Enum("PLACED", "CONFIRMED", "SHIPPED", "DELIVERED", "CANCELLED"),
        nullable=False,
        default="PLACED"
    )
    payment_status = db.Column(
        db.Enum("PENDING", "PAID", "FAILED", "REFUNDED"),
        nullable=False,
        default="PENDING"
    )
    tracking_number = db.Column(db.String(120))
    payment_provider = db.Column(db.String(30), default="RAZORPAY")
    payment_reference = db.Column(db.String(120))
    payment_id = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def public(self):
        return {
            "id": self.id,
            "buyer_id": self.buyer_id,
            "seller_id": self.seller_id,
            "product_id": self.product_id,
            "amount": float(self.amount),
            "status": self.order_status,
            "order_status": self.order_status,
            "payment_status": self.payment_status,
            "tracking_number": self.tracking_number,
            "payment_reference": self.payment_reference,
            "payment_id": self.payment_id
        }


class Message(db.Model):
    __tablename__ = "messages"

    id = db.Column(ID_TYPE, primary_key=True)
    sender_id = db.Column(db.BigInteger, db.ForeignKey("users.id"), nullable=False)
    receiver_id = db.Column(db.BigInteger, db.ForeignKey("users.id"), nullable=False)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Review(db.Model):
    __tablename__ = "reviews"
    __table_args__ = (
        db.UniqueConstraint("order_id", "reviewer_id", name="uq_review_order_reviewer"),
    )

    id = db.Column(ID_TYPE, primary_key=True)
    order_id = db.Column(db.BigInteger, db.ForeignKey("orders.id"), nullable=False)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    reviewer_id = db.Column(db.BigInteger, db.ForeignKey("users.id"), nullable=False)
    seller_id = db.Column(db.BigInteger, db.ForeignKey("users.id"), nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    comment = db.Column(db.String(1000), nullable=False, default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def public(self):
        reviewer = db.session.get(User, self.reviewer_id)
        return {
            "id": self.id,
            "order_id": self.order_id,
            "product_id": self.product_id,
            "reviewer_id": self.reviewer_id,
            "reviewer_name": reviewer.name if reviewer else "Marketplace user",
            "seller_id": self.seller_id,
            "rating": self.rating,
            "comment": self.comment,
            "created_at": self.created_at.isoformat() if self.created_at else None
        }


class ProductReport(db.Model):
    __tablename__ = "product_reports"

    id = db.Column(ID_TYPE, primary_key=True)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    reporter_id = db.Column(db.BigInteger, db.ForeignKey("users.id"), nullable=False)
    reason = db.Column(db.String(80), nullable=False)
    details = db.Column(db.String(1000), nullable=False, default="")
    status = db.Column(
        db.Enum("OPEN", "REVIEWED", "RESOLVED", "DISMISSED"),
        nullable=False,
        default="OPEN"
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def public(self):
        reporter = db.session.get(User, self.reporter_id)
        product = db.session.get(Product, self.product_id)
        return {
            "id": self.id,
            "product_id": self.product_id,
            "product_title": product.title if product else "Product unavailable",
            "reporter_id": self.reporter_id,
            "reporter_name": reporter.name if reporter else "Marketplace user",
            "reason": self.reason,
            "details": self.details,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None
        }


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(ID_TYPE, primary_key=True)
    user_id = db.Column(db.BigInteger, db.ForeignKey("users.id"), nullable=False)
    kind = db.Column(db.String(40), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"))
    order_id = db.Column(db.BigInteger, db.ForeignKey("orders.id"))
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def public(self):
        return {
            "id": self.id,
            "kind": self.kind,
            "message": self.message,
            "product_id": self.product_id,
            "order_id": self.order_id,
            "is_read": self.is_read,
            "created_at": self.created_at.isoformat() if self.created_at else None
        }

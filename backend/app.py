
import os
import json
import hmac
import hashlib
import cloudinary
import cloudinary.uploader

from datetime import datetime
from decimal import Decimal, InvalidOperation

from flask import Flask, request, jsonify
from flask_cors import CORS

from flask_jwt_extended import (
    create_access_token,
    get_jwt_identity,
    jwt_required,
    get_jwt,
    decode_token
)

from flask_socketio import join_room
from werkzeug.exceptions import RequestEntityTooLarge

from sqlalchemy import or_, case, cast, func
from sqlalchemy.exc import IntegrityError

from config import Config
from extensions import db, jwt, socketio
from models import (
    User, Product, ProductImage, Category,
    Wishlist, Order, Message, Review, ProductReport, Notification
)


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)

    if test_config:
        app.config.update(test_config)

    origins = app.config.get("CORS_ORIGINS", "*")
    if isinstance(origins, str):
        origins = origins.split(",")

    CORS(app, origins=origins)
    db.init_app(app)
    jwt.init_app(app)
    socketio.init_app(app, cors_allowed_origins=origins)

    @jwt.token_in_blocklist_loader
    def reject_inactive_users(_header, payload):
        user = db.session.get(User, int(payload["sub"]))
        return not user or not user.is_active

    if app.config.get("MAX_CONTENT_LENGTH") is None:
        app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024

    cloudinary.config(
        cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
        api_key=os.getenv("CLOUDINARY_API_KEY"),
        api_secret=os.getenv("CLOUDINARY_API_SECRET"),
        secure=True
    )

    def current_user_id():
        return int(get_jwt_identity())

    def error(message, code=400):
        return jsonify({"error": message}), code

    @app.errorhandler(RequestEntityTooLarge)
    def request_too_large(_exception):
        return error("Upload request exceeds the 25 MB limit", 413)

    def upload_product_images():
        images = request.files.getlist("images")

        if not images:
            single_image = request.files.get("image")
            if single_image:
                images = [single_image]

        images = [img for img in images if img and img.filename]

        if len(images) > 5:
            return None, "You can upload a maximum of 5 images"

        uploaded_urls = []
        allowed_extensions = {"jpg", "jpeg", "png", "webp"}

        for image in images:
            filename = image.filename or ""

            if "." not in filename:
                return None, "Invalid image filename"

            extension = filename.rsplit(".", 1)[-1].lower()

            if extension not in allowed_extensions:
                return None, "Only JPG, JPEG, PNG and WEBP images are allowed"

            image.stream.seek(0, 2)
            file_size = image.stream.tell()
            image.stream.seek(0)

            if file_size > 5 * 1024 * 1024:
                return None, "Each image must be 5 MB or smaller"

            signature = image.stream.read(12)
            image.stream.seek(0)
            valid_content = (
                signature.startswith(b"\xff\xd8\xff")
                or signature.startswith(b"\x89PNG\r\n\x1a\n")
                or (
                    signature.startswith(b"RIFF")
                    and signature[8:12] == b"WEBP"
                )
            )
            if not valid_content:
                return None, "The uploaded file is not a valid JPG, PNG or WEBP image"

            if not os.getenv("CLOUDINARY_CLOUD_NAME"):
                return None, "Cloudinary credentials are not configured"

            try:
                result = cloudinary.uploader.upload(
                    image,
                    folder="secondhand_marketplace",
                    resource_type="image"
                )
                uploaded_urls.append(result["secure_url"])
            except Exception:
                app.logger.exception("Cloudinary upload failed")
                return None, "Image upload failed. Please try again"

        return uploaded_urls, None

    def parse_attributes(raw):
        if raw in (None, ""):
            return {}

        try:
            attributes = json.loads(raw) if isinstance(raw, str) else raw
        except (ValueError, TypeError):
            raise ValueError("Attributes must be valid JSON")

        if not isinstance(attributes, dict):
            raise ValueError("Attributes must be a JSON object")

        if len(attributes) > 20:
            raise ValueError("You can add a maximum of 20 attributes")

        cleaned = {}

        for key, value in attributes.items():
            key = str(key).strip()
            value = str(value).strip()

            if not key or len(key) > 60:
                raise ValueError("Attribute names must be 1–60 characters")

            if len(value) > 200:
                raise ValueError("Attribute values must be 200 characters or less")

            cleaned[key] = value

        return cleaned

    def add_product_images(product, urls):
        next_order = len(product.images)
        for index, url in enumerate(urls):
            product.images.append(
                ProductImage(
                    image_url=url,
                    sort_order=next_order + index
                )
            )

        if urls and not product.image_url:
            product.image_url = urls[0]

    def message_public(message):
        sender = db.session.get(User, message.sender_id)

        return {
            "id": message.id,
            "sender_id": message.sender_id,
            "sender_name": sender.name if sender else "Unknown",
            "receiver_id": message.receiver_id,
            "product_id": message.product_id,
            "message": message.message,
            "created_at": (
                message.created_at.isoformat()
                if message.created_at else None
            )
        }

    def add_notification(user_id, kind, message, product_id=None, order_id=None):
        db.session.add(Notification(
            user_id=user_id,
            kind=kind,
            message=message,
            product_id=product_id,
            order_id=order_id
        ))

    def save_message(sender_id, product_id, receiver_id, message_text):
        product = db.session.get(Product, product_id)

        if not product or product.is_hidden:
            return None, "Product not found", 404

        if not message_text:
            return None, "Message cannot be empty", 400

        if len(message_text) > 2000:
            return None, "Message is too long", 400

        if sender_id == receiver_id:
            return None, "You cannot message yourself", 400

        receiver = db.session.get(User, receiver_id)

        if not receiver or not receiver.is_active:
            return None, "Receiver not found", 404

        # Every conversation must be between the product seller
        # and another user.
        if sender_id != product.seller_id and receiver_id != product.seller_id:
            return None, "Invalid conversation", 403

        if sender_id == product.seller_id:
            # A seller can only reply to a buyer who contacted them.
            previous = Message.query.filter(
                Message.product_id == product_id,
                or_(
                    (Message.sender_id == receiver_id) &
                    (Message.receiver_id == sender_id),
                    (Message.sender_id == sender_id) &
                    (Message.receiver_id == receiver_id)
                )
            ).first()

            if not previous:
                return None, "The buyer has not started this conversation", 403

        new_message = Message(
            sender_id=sender_id,
            receiver_id=receiver_id,
            product_id=product_id,
            message=message_text
        )

        db.session.add(new_message)
        db.session.commit()

        payload = message_public(new_message)
        add_notification(
            receiver_id,
            "message",
            f"New message from {payload['sender_name']}",
            product_id=product_id
        )
        db.session.commit()

        socketio.emit(
            "new_message",
            payload,
            room=f"user:{receiver_id}"
        )

        socketio.emit(
            "new_message",
            payload,
            room=f"user:{sender_id}"
        )

        return payload, None, 201

    # --------------------------------------------------
    # HEALTH
    # --------------------------------------------------

    @app.get("/api/health")
    def health():
        return jsonify({
            "status": "ok",
            "service": "SecondHandMarketplace API"
        })

    # --------------------------------------------------
    # AUTHENTICATION
    # --------------------------------------------------

    @app.post("/api/auth/register")
    def register():
        data = request.get_json(silent=True) or {}

        name = str(data.get("name", "")).strip()
        email = str(data.get("email", "")).strip().lower()
        password = data.get("password")
        if not name or not email or not isinstance(password, str):
            return error("name, email and password are required")

        if len(password) < 8 or len(password) > 128:
            return error("Password must contain 8–128 characters")

        if (
            len(name) > 120
            or len(email) > 190
            or len(str(data.get("phone") or "")) > 30
            or len(str(data.get("city") or "")) > 100
        ):
            return error("Name, email, or password is invalid")

        if User.query.filter_by(email=email).first():
            return error("Email already registered", 409)

        user = User(
            name=name,
            email=email,
            phone=data.get("phone"),
            city=data.get("city"),
            last_seen=datetime.utcnow()
        )

        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        token = create_access_token(
            identity=str(user.id),
            additional_claims={"role": user.role}
        )

        return jsonify({
            "user": user.public(),
            "access_token": token
        }), 201

    @app.post("/api/auth/login")
    def login():
        data = request.get_json(silent=True) or {}

        email = str(data.get("email", "")).strip().lower()
        user = User.query.filter_by(email=email).first()
        password = data.get("password")

        if not user or not user.is_active or not isinstance(password, str) or not user.check_password(password):
            return error("Invalid email or password", 401)

        user.last_seen = datetime.utcnow()
        db.session.commit()

        token = create_access_token(
            identity=str(user.id),
            additional_claims={"role": user.role}
        )

        return jsonify({
            "user": user.public(),
            "access_token": token
        })

    @app.get("/api/auth/me")
    @jwt_required()
    def me():
        user = db.session.get(User, current_user_id())

        if not user:
            return error("User not found", 404)

        return jsonify({"user": user.public()})

    # --------------------------------------------------
    # ONLINE / OFFLINE STATUS
    # --------------------------------------------------

    @app.post("/api/presence/heartbeat")
    @jwt_required()
    def presence_heartbeat():
        user = db.session.get(User, current_user_id())

        if not user:
            return error("User not found", 404)

        user.last_seen = datetime.utcnow()
        db.session.commit()

        return jsonify({
            "message": "Presence updated",
            "is_online": True
        })

    # --------------------------------------------------
    # PROFILE
    # --------------------------------------------------

    @app.get("/api/profile")
    @jwt_required()
    def get_profile():
        uid = current_user_id()
        user = db.session.get(User, uid)

        if not user:
            return error("User not found", 404)

        selling_products = Product.query.filter_by(
            seller_id=uid
        ).order_by(Product.created_at.desc()).all()

        purchase_orders = Order.query.filter_by(
            buyer_id=uid
        ).order_by(Order.created_at.desc()).all()

        sales_orders = Order.query.filter_by(
            seller_id=uid
        ).order_by(Order.created_at.desc()).all()

        wishlist_rows = Wishlist.query.filter_by(user_id=uid).all()

        wishlist_products = [
            db.session.get(Product, item.product_id)
            for item in wishlist_rows
        ]

        def order_details(order):
            product = db.session.get(Product, order.product_id)

            return {
                "order": order.public(),
                "product": product.public() if product else None
            }

        return jsonify({
            "user": user.public(),

            "selling_products": [
                product.public() for product in selling_products
            ],

            "purchases": [
                order_details(order) for order in purchase_orders
            ],

            "sales": [
                order_details(order) for order in sales_orders
            ],

            "wishlist": [
                product.public()
                for product in wishlist_products if product
            ],

            "stats": {
                "total_listings": len(selling_products),
                "active_listings": sum(
                    p.status == "ACTIVE" for p in selling_products
                ),
                "sold_listings": sum(
                    p.status == "SOLD" for p in selling_products
                ),
                "products_bought": sum(
                    o.payment_status == "PAID" for o in purchase_orders
                ),
                "pending_purchases": sum(
                    o.payment_status == "PENDING" for o in purchase_orders
                ),
                "completed_sales": sum(
                    o.payment_status == "PAID" for o in sales_orders
                ),
                "pending_sales": sum(
                    o.payment_status == "PENDING" for o in sales_orders
                ),
                "total_product_views": sum(p.view_count or 0 for p in selling_products),
                "sales_revenue": float(sum(
                    (o.amount for o in sales_orders if o.payment_status == "PAID"),
                    Decimal("0")
                )),
                "wishlist_count": len(wishlist_products)
            }
        })

    @app.put("/api/profile")
    @jwt_required()
    def update_profile():
        user = db.session.get(User, current_user_id())

        if not user:
            return error("User not found", 404)

        data = request.get_json(silent=True) or {}

        if "name" in data:
            name = str(data["name"]).strip()

            if not name or len(name) > 120:
                return error("Name must contain 1–120 characters")

            user.name = name

        if "phone" in data:
            phone = str(data["phone"]).strip()
            if len(phone) > 30:
                return error("Phone must be 30 characters or less")
            user.phone = phone

        if "city" in data:
            city = str(data["city"]).strip()
            if len(city) > 100:
                return error("City must be 100 characters or less")
            user.city = city

        db.session.commit()

        return jsonify({
            "message": "Profile updated successfully",
            "user": user.public()
        })

    # --------------------------------------------------
    # CATEGORIES
    # --------------------------------------------------

    @app.get("/api/categories")
    def list_categories():
        categories = Category.query.filter_by(
            is_active=True
        ).order_by(Category.name.asc()).all()

        return jsonify({
            "categories": [c.public() for c in categories]
        })

    @app.get("/api/admin/categories")
    @jwt_required()
    def admin_list_categories():
        if not require_admin():
            return error("Admin access required", 403)
        categories = Category.query.order_by(Category.name.asc()).all()
        return jsonify({"categories": [category.public() for category in categories]})

    def require_admin():
        user = db.session.get(User, current_user_id())

        if not user or user.role != "ADMIN":
            return None

        return user

    @app.get("/api/admin/users")
    @jwt_required()
    def admin_users():
        if not require_admin():
            return error("Admin access required", 403)
        users = User.query.order_by(User.created_at.desc()).limit(500).all()
        return jsonify({"users": [user.public() for user in users]})

    @app.patch("/api/admin/users/<int:user_id>")
    @jwt_required()
    def admin_update_user(user_id):
        admin = require_admin()
        if not admin:
            return error("Admin access required", 403)
        user = db.session.get(User, user_id)
        if not user:
            return error("User not found", 404)

        data = request.get_json(silent=True) or {}
        if "role" in data:
            if data["role"] not in ("USER", "ADMIN"):
                return error("Role must be USER or ADMIN")
            if user.id == admin.id and data["role"] != "ADMIN":
                return error("You cannot remove your own admin role")
            user.role = data["role"]
        if "is_active" in data:
            active = data["is_active"]
            if not isinstance(active, bool):
                return error("is_active must be a boolean")
            if user.id == admin.id and not active:
                return error("You cannot deactivate your own account")
            if not active and user.role == "ADMIN":
                active_admins = User.query.filter_by(role="ADMIN", is_active=True).count()
                if active_admins <= 1:
                    return error("At least one active admin must remain")
            user.is_active = active
        db.session.commit()
        return jsonify({"user": user.public()})

    @app.get("/api/admin/products")
    @jwt_required()
    def admin_products():
        if not require_admin():
            return error("Admin access required", 403)
        products = Product.query.order_by(Product.created_at.desc()).limit(500).all()
        return jsonify({"products": [product.public() for product in products]})

    @app.delete("/api/admin/products/<int:product_id>")
    @jwt_required()
    def admin_delete_product(product_id):
        if not require_admin():
            return error("Admin access required", 403)
        product = db.session.get(Product, product_id)
        if not product or product.is_hidden:
            return error("Product not found", 404)
        product.is_hidden = True
        for row in Wishlist.query.filter_by(product_id=product_id).all():
            add_notification(
                row.user_id, "moderation",
                f"{product.title} is no longer available",
                product_id=product_id
            )
        db.session.commit()
        return jsonify({"message": "Product removed from the marketplace"})

    @app.get("/api/admin/reports")
    @jwt_required()
    def admin_reports():
        if not require_admin():
            return error("Admin access required", 403)
        reports = ProductReport.query.order_by(
            ProductReport.created_at.desc()
        ).limit(500).all()
        return jsonify({"reports": [report.public() for report in reports]})

    @app.patch("/api/admin/reports/<int:report_id>")
    @jwt_required()
    def admin_update_report(report_id):
        if not require_admin():
            return error("Admin access required", 403)
        report = db.session.get(ProductReport, report_id)
        if not report:
            return error("Report not found", 404)
        status = (request.get_json(silent=True) or {}).get("status", "")
        if status not in ("OPEN", "REVIEWED", "RESOLVED", "DISMISSED"):
            return error("Invalid report status")
        report.status = status
        db.session.commit()
        return jsonify({"report": report.public()})

    @app.get("/api/seller/dashboard")
    @jwt_required()
    def seller_dashboard():
        seller_id = current_user_id()
        listings = Product.query.filter_by(seller_id=seller_id).order_by(
            Product.created_at.desc()
        ).all()
        orders = Order.query.filter_by(seller_id=seller_id).order_by(
            Order.created_at.desc()
        ).all()
        return jsonify({
            "stats": {
                "total_listings": len(listings),
                "active_listings": sum(p.status == "ACTIVE" for p in listings),
                "reserved_listings": sum(p.status == "RESERVED" for p in listings),
                "sold_listings": sum(p.status == "SOLD" for p in listings),
                "total_views": sum(p.view_count or 0 for p in listings),
                "total_sales": sum(o.payment_status == "PAID" for o in orders),
                "sales_revenue": float(sum(
                    (o.amount for o in orders if o.payment_status == "PAID"),
                    Decimal("0")
                ))
            },
            "products": [p.public() for p in listings],
            "orders": [o.public() for o in orders]
        })

    @app.get("/api/notifications")
    @jwt_required()
    def get_notifications():
        notifications = Notification.query.filter_by(
            user_id=current_user_id()
        ).order_by(Notification.created_at.desc()).limit(100).all()
        return jsonify({
            "notifications": [item.public() for item in notifications],
            "unread_count": sum(not item.is_read for item in notifications)
        })

    @app.patch("/api/notifications/<int:notification_id>/read")
    @jwt_required()
    def read_notification(notification_id):
        notification = db.session.get(Notification, notification_id)
        if not notification or notification.user_id != current_user_id():
            return error("Notification not found", 404)
        notification.is_read = True
        db.session.commit()
        return jsonify({"notification": notification.public()})

    @app.patch("/api/notifications/read-all")
    @jwt_required()
    def read_all_notifications():
        Notification.query.filter_by(
            user_id=current_user_id(), is_read=False
        ).update({"is_read": True})
        db.session.commit()
        return jsonify({"message": "Notifications marked as read"})

    @app.post("/api/categories")
    @jwt_required()
    def create_category():
        if not require_admin():
            return error("Admin access required", 403)

        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()

        if not name or len(name) > 100:
            return error("Category name must be 1–100 characters")

        if Category.query.filter(
            func.lower(Category.name) == name.lower()
        ).first():
            return error("Category already exists", 409)

        category = Category(name=name)
        db.session.add(category)
        db.session.commit()

        return jsonify({"category": category.public()}), 201

    @app.put("/api/categories/<int:category_id>")
    @jwt_required()
    def update_category(category_id):
        if not require_admin():
            return error("Admin access required", 403)

        category = db.session.get(Category, category_id)

        if not category:
            return error("Category not found", 404)

        data = request.get_json(silent=True) or {}

        if "name" in data:
            name = str(data["name"]).strip()

            if not name or len(name) > 100:
                return error("Invalid category name")

            existing = Category.query.filter(
                func.lower(Category.name) == name.lower(),
                Category.id != category_id
            ).first()

            if existing:
                return error("Category already exists", 409)

            previous_name = category.name
            category.name = name
            Product.query.filter_by(category=previous_name).update(
                {Product.category: name}, synchronize_session=False
            )

        if "is_active" in data:
            category.is_active = bool(data["is_active"])

        db.session.commit()

        return jsonify({"category": category.public()})

    @app.delete("/api/categories/<int:category_id>")
    @jwt_required()
    def delete_category(category_id):
        if not require_admin():
            return error("Admin access required", 403)

        category = db.session.get(Category, category_id)

        if not category:
            return error("Category not found", 404)

        # Deactivate instead of deleting, so existing products
        # keep their category text.
        category.is_active = False
        db.session.commit()

        return jsonify({"message": "Category deactivated"})

    # --------------------------------------------------
    # PRODUCT SEARCH / RANKING
    # --------------------------------------------------

    @app.get("/api/products")
    def list_products():
        q = Product.query.filter_by(status="ACTIVE", is_hidden=False)

        search = request.args.get("q", "").strip()

        if search:
            if len(search) > 120:
                return error("Search text must be 120 characters or less")
            term = f"%{search}%"

            q = q.filter(or_(
                Product.title.ilike(term),
                Product.description.ilike(term),
                Product.category.ilike(term),
                Product.city.ilike(term),
                cast(Product.attributes, db.String).ilike(term)
            ))

        category = request.args.get("category", "").strip()

        if category:
            q = q.filter(Product.category.ilike(category))

        city = request.args.get("city", "").strip()

        if city:
            q = q.filter(Product.city.ilike(f"%{city}%"))

        seller = request.args.get("seller", "").strip()

        if seller:
            q = q.filter(
                Product.seller.has(User.name.ilike(f"%{seller}%"))
            )

        min_price = request.args.get("min_price")
        max_price = request.args.get("max_price")

        min_value = None
        max_value = None

        if min_price not in (None, ""):
            try:
                min_value = Decimal(min_price)

                if not min_value.is_finite() or min_value < 0:
                    return error("Invalid minimum price")
            except (InvalidOperation, ValueError):
                return error("min_price must be numeric")

            q = q.filter(Product.price >= min_value)

        if max_price not in (None, ""):
            try:
                max_value = Decimal(max_price)

                if not max_value.is_finite() or max_value < 0:
                    return error("Invalid maximum price")
            except (InvalidOperation, ValueError):
                return error("max_price must be numeric")

            q = q.filter(Product.price <= max_value)

        if min_value is not None and max_value is not None:
            if min_value > max_value:
                return error("Minimum price cannot exceed maximum price")

        sort = request.args.get("sort", "newest").strip().lower()

        if sort == "price_low":
            q = q.order_by(Product.price.asc())

        elif sort == "price_high":
            q = q.order_by(Product.price.desc())

        elif sort == "popular":
            q = q.order_by(
                Product.view_count.desc(),
                Product.created_at.desc()
            )

        elif sort == "relevance":
            if search:
                term = f"%{search}%"
                relevance = case(
                    (Product.title.ilike(term), 4),
                    (Product.category.ilike(term), 3),
                    (Product.description.ilike(term), 2),
                    else_=1
                )

                q = q.order_by(
                    relevance.desc(),
                    Product.view_count.desc(),
                    Product.created_at.desc()
                )
            else:
                q = q.order_by(Product.created_at.desc())

        elif sort == "newest":
            q = q.order_by(Product.created_at.desc())

        else:
            return error(
                "Invalid sort option. Use newest, price_low, price_high, popular or relevance"
            )

        products = q.limit(100).all()
        result = []

        for product in products:
            item = product.public()

            item["seller"] = {
                "id": product.seller.id,
                "name": product.seller.name,
                "city": product.seller.city or "Not provided",
                "is_online": product.seller.is_online
            } if product.seller else None

            result.append(item)

        return jsonify({"products": result})

    @app.get("/api/products/recent")
    def recent_products():
        products = Product.query.filter_by(
            status="ACTIVE",
            is_hidden=False
        ).order_by(
            Product.created_at.desc()
        ).limit(8).all()

        return jsonify({
            "products": [p.public() for p in products]
        })

    @app.get("/api/products/recently-viewed")
    def recently_viewed_products():
        raw_ids = request.args.get("ids", "")
        try:
            ids = [int(value) for value in raw_ids.split(",") if value]
        except ValueError:
            return error("Product IDs must be integers")
        ids = list(dict.fromkeys(ids))
        if len(ids) > 8 or any(product_id <= 0 for product_id in ids):
            return error("Provide up to 8 valid product IDs")
        products = Product.query.filter(
            Product.id.in_(ids),
            Product.is_hidden.is_(False)
        ).all() if ids else []
        by_id = {product.id: product for product in products}
        return jsonify({
            "products": [
                by_id[product_id].public()
                for product_id in ids if product_id in by_id
            ]
        })

    # --------------------------------------------------
    # CREATE PRODUCT
    # --------------------------------------------------

    @app.post("/api/products")
    @jwt_required()
    def create_product():
        data = request.form

        required = [
            "title", "description", "category",
            "item_condition", "price", "city"
        ]

        if any(not str(data.get(k, "")).strip() for k in required):
            return error("All product fields are required")

        if (
            len(data["title"].strip()) > 180
            or len(data["category"].strip()) > 100
            or len(data["city"].strip()) > 100
            or len(data["description"].strip()) > 10000
        ):
            return error("Product title, category, city, or description is too long")

        category = Category.query.filter(
            func.lower(Category.name) == data["category"].strip().lower(),
            Category.is_active.is_(True)
        ).first()
        if not category:
            return error("Choose an active product category")

        try:
            price = Decimal(str(data["price"]))

            if not price.is_finite() or price <= 0:
                return error("Price must be greater than zero")
        except (InvalidOperation, ValueError):
            return error("Price must be numeric")

        if data["item_condition"] not in ("LIKE_NEW", "GOOD", "FAIR"):
            return error("Invalid item condition")

        try:
            attributes = parse_attributes(data.get("attributes"))
        except ValueError as exc:
            return error(str(exc))

        urls, upload_error = upload_product_images()

        if upload_error:
            return error(upload_error)

        product = Product(
            seller_id=current_user_id(),
            title=data["title"].strip(),
            description=data["description"].strip(),
            category=category.name,
            item_condition=data["item_condition"],
            price=price,
            city=data["city"].strip(),
            image_url=urls[0] if urls else None,
            attributes=attributes
        )

        db.session.add(product)

        for index, url in enumerate(urls):
            product.images.append(
                ProductImage(image_url=url, sort_order=index)
            )

        db.session.commit()

        return jsonify({"product": product.public()}), 201

    # --------------------------------------------------
    # PRODUCT DETAILS / VIEWS / RELATED PRODUCTS
    # --------------------------------------------------

    @app.get("/api/products/<int:product_id>")
    def get_product(product_id):
        product = db.session.get(Product, product_id)

        if not product or product.is_hidden:
            return error("Product not found", 404)

        Product.query.filter_by(id=product_id).update(
            {Product.view_count: Product.view_count + 1},
            synchronize_session=False
        )

        db.session.commit()
        product = db.session.get(Product, product_id)

        related = Product.query.filter(
            Product.status == "ACTIVE",
            Product.is_hidden.is_(False),
            Product.id != product_id,
            Product.category == product.category
        ).order_by(
            Product.created_at.desc()
        ).limit(4).all()

        product_data = product.public()

        product_data["seller"] = {
            "id": product.seller.id,
            "name": product.seller.name,
            "city": product.seller.city or "Not provided",
            "is_online": product.seller.is_online,
            "rating": db.session.query(func.avg(Review.rating)).filter(
                Review.seller_id == product.seller_id
            ).scalar(),
            "review_count": Review.query.filter_by(
                seller_id=product.seller_id
            ).count()
        } if product.seller else None
        if product_data["seller"] and product_data["seller"]["rating"] is not None:
            product_data["seller"]["rating"] = round(
                float(product_data["seller"]["rating"]), 1
            )
        product_data["related_products"] = [p.public() for p in related]
        review_rows = Review.query.filter_by(
            product_id=product_id
        ).order_by(Review.created_at.desc()).all()
        product_data["reviews"] = [review.public() for review in review_rows]
        product_data["rating"] = (
            round(sum(review.rating for review in review_rows) / len(review_rows), 1)
            if review_rows else None
        )
        product_data["review_count"] = len(review_rows)

        return jsonify({
            "product": product_data,
            "related_products": [p.public() for p in related]
        })

    # --------------------------------------------------
    # UPDATE PRODUCT
    # --------------------------------------------------

    @app.put("/api/products/<int:product_id>")
    @jwt_required()
    def update_product(product_id):
        product = db.session.get(Product, product_id)

        if not product or product.is_hidden:
            return error("Product not found", 404)

        if product.seller_id != current_user_id():
            return error("Not authorized", 403)

        if product.status != "ACTIVE":
            return error("Only active listings can be edited", 409)

        if request.content_type and "multipart/form-data" in request.content_type:
            data = request.form
        else:
            data = request.get_json(silent=True) or {}

        for field in ("title", "description", "category", "city"):
            if field in data:
                value = str(data[field]).strip()

                if not value:
                    return error(f"{field} cannot be empty")

                if field == "category":
                    category = Category.query.filter(
                        func.lower(Category.name) == value.lower(),
                        Category.is_active.is_(True)
                    ).first()
                    if not category and value.lower() != product.category.lower():
                        return error("Choose an active product category")
                    if category:
                        value = category.name
                setattr(product, field, value)

        if "price" in data:
            try:
                price = Decimal(str(data["price"]))

                if not price.is_finite() or price <= 0:
                    return error("Price must be greater than zero")

                product.price = price
            except (InvalidOperation, ValueError):
                return error("Price must be numeric")

        if "item_condition" in data:
            if data["item_condition"] not in ("LIKE_NEW", "GOOD", "FAIR"):
                return error("Invalid condition")

            product.item_condition = data["item_condition"]

        if "attributes" in data:
            try:
                product.attributes = parse_attributes(data["attributes"])
            except ValueError as exc:
                return error(str(exc))

        if "image_url" in data:
            product.image_url = data["image_url"]

        if "remove_image_ids" in data:
            try:
                raw_remove_ids = data["remove_image_ids"]
                remove_ids = (
                    json.loads(raw_remove_ids)
                    if isinstance(raw_remove_ids, str) else raw_remove_ids
                )
                if not isinstance(remove_ids, list) or any(
                    not isinstance(image_id, int) for image_id in remove_ids
                ):
                    return error("remove_image_ids must be a list of image IDs")
            except (ValueError, TypeError):
                return error("remove_image_ids must be valid JSON")

            existing_ids = {image.id for image in product.images}
            if any(image_id not in existing_ids for image_id in remove_ids):
                return error("One or more images do not belong to this product")

            for image in list(product.images):
                if image.id in remove_ids:
                    product.images.remove(image)

        if "remove_image_urls" in data:
            try:
                raw_remove_urls = data["remove_image_urls"]
                remove_urls = (
                    json.loads(raw_remove_urls)
                    if isinstance(raw_remove_urls, str) else raw_remove_urls
                )
                if not isinstance(remove_urls, list) or any(
                    not isinstance(url, str) for url in remove_urls
                ):
                    return error("remove_image_urls must be a list of image URLs")
            except (ValueError, TypeError):
                return error("remove_image_urls must be valid JSON")
            known_urls = {image.image_url for image in product.images}
            if product.image_url:
                known_urls.add(product.image_url)
            if any(url not in known_urls for url in remove_urls):
                return error("One or more image URLs do not belong to this product")
            for image in list(product.images):
                if image.image_url in remove_urls:
                    product.images.remove(image)
            if product.image_url in remove_urls:
                product.image_url = None

        if request.files:
            urls, upload_error = upload_product_images()

            if upload_error:
                return error(upload_error)

            if len(product.images) + len(urls) > 5:
                return error("A listing can have a maximum of 5 images")

            add_product_images(product, urls)

        for field, max_length in (
            ("title", 180), ("category", 100), ("city", 100),
            ("description", 10000)
        ):
            if field in data and len(str(data[field]).strip()) > max_length:
                return error(f"{field} is too long")

        product.images.sort(key=lambda image: image.sort_order)
        if product.images:
            product.image_url = product.images[0].image_url
        elif "image_url" not in data:
            product.image_url = None

        db.session.commit()

        return jsonify({"product": product.public()})

    @app.delete("/api/products/<int:product_id>")
    @jwt_required()
    def delete_product(product_id):
        product = db.session.get(Product, product_id)

        if not product or product.is_hidden:
            return error("Product not found", 404)

        if product.seller_id != current_user_id():
            return error("Not authorized", 403)

        if product.status != "ACTIVE":
            return error("Only active listings can be removed", 409)

        has_history = (
            Order.query.filter_by(product_id=product_id).first()
            or Message.query.filter_by(product_id=product_id).first()
            or ProductReport.query.filter_by(product_id=product_id).first()
            or Notification.query.filter_by(product_id=product_id).first()
        )
        if has_history:
            product.is_hidden = True
        else:
            db.session.delete(product)
        db.session.commit()

        return jsonify({"message": "Listing deleted"})

    @app.patch("/api/products/<int:product_id>/status")
    @jwt_required()
    def update_product_status(product_id):
        product = db.session.get(Product, product_id)
        if not product or product.is_hidden:
            return error("Product not found", 404)
        if product.seller_id != current_user_id():
            return error("Not authorized", 403)

        data = request.get_json(silent=True) or {}
        status = str(data.get("status", "")).upper()
        if status not in ("ACTIVE", "RESERVED", "SOLD"):
            return error("Status must be ACTIVE, RESERVED or SOLD")
        if product.status == "SOLD" and status != "SOLD":
            return error("Sold listings cannot be reopened", 409)
        if status == "ACTIVE" and Order.query.filter(
            Order.product_id == product_id,
            Order.order_status != "CANCELLED"
        ).first():
            return error("Cancel or complete the existing order before relisting", 409)

        product.status = status
        if status != "ACTIVE":
            for row in Wishlist.query.filter_by(product_id=product.id).all():
                add_notification(
                    row.user_id, "wishlist", f"{product.title} is now {status.lower()}",
                    product_id=product.id
                )
        db.session.commit()
        return jsonify({"product": product.public()})

    # --------------------------------------------------
    # WISHLIST
    # --------------------------------------------------

    @app.get("/api/wishlist")
    @jwt_required()
    def get_wishlist():
        rows = Wishlist.query.filter_by(
            user_id=current_user_id()
        ).all()

        products = [
            db.session.get(Product, row.product_id)
            for row in rows
        ]

        return jsonify({
            "products": [p.public() for p in products if p]
        })

    @app.post("/api/wishlist/<int:product_id>")
    @jwt_required()
    def add_wishlist(product_id):
        product = db.session.get(Product, product_id)

        if not product or product.is_hidden:
            return error("Product not found", 404)

        if product.seller_id == current_user_id():
            return error("Cannot wishlist your own listing")

        try:
            db.session.add(Wishlist(
                user_id=current_user_id(),
                product_id=product_id
            ))
            add_notification(
                product.seller_id,
                "wishlist",
                "A buyer added your listing to their wishlist",
                product_id=product_id
            )
            db.session.commit()
        except IntegrityError:
            db.session.rollback()

        return jsonify({"message": "Added to wishlist"})

    @app.delete("/api/wishlist/<int:product_id>")
    @jwt_required()
    def remove_wishlist(product_id):
        Wishlist.query.filter_by(
            user_id=current_user_id(),
            product_id=product_id
        ).delete()

        db.session.commit()

        return jsonify({"message": "Removed from wishlist"})

    # --------------------------------------------------
    # ORDERS
    # --------------------------------------------------

    @app.post("/api/orders")
    @jwt_required()
    def create_order():
        data = request.get_json(silent=True) or {}

        product = Product.query.filter_by(
            id=data.get("product_id")
        ).with_for_update().first()

        if not product or product.is_hidden:
            return error("Product not found", 404)

        if product.seller_id == current_user_id():
            return error("You cannot buy your own product")

        if product.status != "ACTIVE":
            return error("Product is no longer available", 409)

        product.status = "RESERVED"

        order = Order(
            buyer_id=current_user_id(),
            seller_id=product.seller_id,
            product_id=product.id,
            amount=product.price,
            status="PENDING"
        )

        db.session.add(order)
        db.session.commit()
        add_notification(
            product.seller_id,
            "order",
            f"New purchase request for {product.title}",
            product_id=product.id,
            order_id=order.id
        )
        add_notification(
            current_user_id(),
            "order",
            f"Your purchase request for {product.title} was created",
            product_id=product.id,
            order_id=order.id
        )
        db.session.commit()

        return jsonify({"order": order.public()}), 201

    @app.get("/api/orders")
    @jwt_required()
    def list_orders():
        uid = current_user_id()

        rows = Order.query.filter(
            or_(
                Order.buyer_id == uid,
                Order.seller_id == uid
            )
        ).order_by(Order.created_at.desc()).all()

        orders = []

        for order in rows:
            product = db.session.get(Product, order.product_id)
            buyer = db.session.get(User, order.buyer_id)
            seller = db.session.get(User, order.seller_id)

            orders.append({
                **order.public(),
                "product": product.public() if product else None,
                "buyer_name": buyer.name if buyer else "Unknown",
                "seller_name": seller.name if seller else "Unknown",
                "order_type": (
                    "purchase" if order.buyer_id == uid else "sale"
                )
            })

        return jsonify({"orders": orders})

    @app.patch("/api/orders/<int:order_id>")
    @jwt_required()
    def update_order(order_id):
        order = db.session.get(Order, order_id)
        if not order:
            return error("Order not found", 404)
        user_id = current_user_id()
        if user_id not in (order.buyer_id, order.seller_id):
            return error("Not authorized", 403)

        data = request.get_json(silent=True) or {}
        action = data.get("action")
        product = db.session.get(Product, order.product_id)

        if action == "cancel":
            if order.payment_status == "PAID" or order.order_status in (
                "SHIPPED", "DELIVERED", "CANCELLED"
            ):
                return error("This order can no longer be cancelled", 409)
            order.order_status = "CANCELLED"
            order.status = "CANCELLED"
            if product and product.status == "RESERVED":
                product.status = "ACTIVE"
        elif user_id == order.seller_id and action in (
            "confirm", "ship", "deliver"
        ):
            allowed = {
                ("PLACED", "confirm"): "CONFIRMED",
                ("CONFIRMED", "ship"): "SHIPPED",
                ("SHIPPED", "deliver"): "DELIVERED"
            }
            next_status = allowed.get((order.order_status, action))
            if not next_status:
                return error("Invalid order status transition", 409)
            if action == "ship":
                if order.payment_status != "PAID":
                    return error("Payment must be verified before shipment", 409)
                tracking_number = str(data.get("tracking_number", "")).strip()
                if not tracking_number or len(tracking_number) > 120:
                    return error("A valid tracking number is required to ship")
                order.tracking_number = tracking_number
            order.order_status = next_status
            if action == "deliver" and product:
                product.status = "SOLD"
        else:
            return error("Unsupported order action", 400)

        db.session.commit()
        recipient_id = (
            order.seller_id if user_id == order.buyer_id else order.buyer_id
        )
        add_notification(
            recipient_id,
            "order",
            f"Order #{order.id} is now {order.order_status.lower()}",
            product_id=order.product_id,
            order_id=order.id
        )
        db.session.commit()
        return jsonify({"order": order.public()})

    @app.post("/api/orders/<int:order_id>/reviews")
    @jwt_required()
    def create_review(order_id):
        order = db.session.get(Order, order_id)
        if not order or order.buyer_id != current_user_id():
            return error("Order not found", 404)
        if order.payment_status != "PAID" or order.order_status != "DELIVERED":
            return error("You can review an order after it is delivered", 409)
        if Review.query.filter_by(
            order_id=order_id, reviewer_id=current_user_id()
        ).first():
            return error("You have already reviewed this order", 409)

        data = request.get_json(silent=True) or {}
        try:
            rating = int(data.get("rating"))
        except (TypeError, ValueError):
            return error("Rating must be an integer from 1 to 5")
        comment = str(data.get("comment", "")).strip()
        if rating < 1 or rating > 5 or len(comment) > 1000:
            return error("Rating must be 1–5 and comment must be under 1000 characters")

        review = Review(
            order_id=order.id,
            product_id=order.product_id,
            reviewer_id=current_user_id(),
            seller_id=order.seller_id,
            rating=rating,
            comment=comment
        )
        db.session.add(review)
        add_notification(
            order.seller_id,
            "review",
            f"You received a {rating}-star seller review",
            product_id=order.product_id,
            order_id=order.id
        )
        db.session.commit()
        return jsonify({"review": review.public()}), 201

    @app.get("/api/sellers/<int:seller_id>/reviews")
    def seller_reviews(seller_id):
        seller = db.session.get(User, seller_id)
        if not seller:
            return error("Seller not found", 404)
        reviews = Review.query.filter_by(seller_id=seller_id).order_by(
            Review.created_at.desc()
        ).limit(100).all()
        return jsonify({
            "reviews": [review.public() for review in reviews],
            "rating": (
                round(sum(review.rating for review in reviews) / len(reviews), 1)
                if reviews else None
            ),
            "review_count": len(reviews)
        })

    @app.post("/api/products/<int:product_id>/reports")
    @jwt_required()
    def report_product(product_id):
        product = db.session.get(Product, product_id)
        if not product or product.is_hidden:
            return error("Product not found", 404)
        if product.seller_id == current_user_id():
            return error("You cannot report your own listing")
        if ProductReport.query.filter_by(
            product_id=product_id,
            reporter_id=current_user_id(),
            status="OPEN"
        ).first():
            return error("You already have an open report for this listing", 409)
        data = request.get_json(silent=True) or {}
        reason = str(data.get("reason", "")).strip()
        details = str(data.get("details", "")).strip()
        allowed_reasons = {
            "SCAM", "PROHIBITED", "MISLEADING", "DUPLICATE", "OTHER"
        }
        if reason not in allowed_reasons:
            return error("Choose a valid report reason")
        if len(details) > 1000:
            return error("Report details must be 1000 characters or less")
        report = ProductReport(
            product_id=product_id,
            reporter_id=current_user_id(),
            reason=reason,
            details=details
        )
        db.session.add(report)
        db.session.commit()
        return jsonify({"report": report.public()}), 201

    # --------------------------------------------------
    # IMAGE UPLOAD ENDPOINT
    # --------------------------------------------------

    @app.post("/api/uploads/image")
    @jwt_required()
    def upload_image():
        image = request.files.get("image")

        if not image:
            return error("Image file is required")

        urls, upload_error = upload_product_images()

        if upload_error:
            return error(upload_error)

        return jsonify({"image_url": urls[0]}), 201

    # --------------------------------------------------
    # MESSAGING
    # --------------------------------------------------

    @app.post("/api/products/<int:product_id>/messages")
    @jwt_required()
    def contact_seller(product_id):
        data = request.get_json(silent=True) or {}

        sender_id = current_user_id()
        message_text = str(data.get("message", "")).strip()
        receiver_id = data.get("receiver_id")

        product = db.session.get(Product, product_id)

        if not product:
            return error("Product not found", 404)

        if receiver_id in (None, ""):
            receiver_id = product.seller_id
        else:
            try:
                receiver_id = int(receiver_id)
            except (TypeError, ValueError):
                return error("Invalid receiver")

        payload, message_error, status = save_message(
            sender_id,
            product_id,
            receiver_id,
            message_text
        )

        if message_error:
            return error(message_error, status)

        return jsonify({
            "message": "Message sent successfully",
            "data": payload
        }), 201

    @app.get("/api/messages/<int:product_id>/<int:other_user_id>")
    @jwt_required()
    def get_conversation(product_id, other_user_id):
        user_id = current_user_id()
        product = db.session.get(Product, product_id)

        if not product:
            return error("Product not found", 404)

        if user_id == other_user_id:
            return error("Invalid conversation", 400)

        # The seller must be one of the two participants.
        if product.seller_id not in (user_id, other_user_id):
            return error("Not authorized", 403)

        existing = Message.query.filter(
            Message.product_id == product_id,
            or_(
                (Message.sender_id == user_id) &
                (Message.receiver_id == other_user_id),
                (Message.sender_id == other_user_id) &
                (Message.receiver_id == user_id)
            )
        ).first()

        if not existing:
            return error("Conversation not found", 404)

        messages = Message.query.filter(
            Message.product_id == product_id,
            or_(
                (Message.sender_id == user_id) &
                (Message.receiver_id == other_user_id),
                (Message.sender_id == other_user_id) &
                (Message.receiver_id == user_id)
            )
        ).order_by(Message.created_at.asc()).all()

        return jsonify({
            "messages": [message_public(m) for m in messages]
        })

    @app.get("/api/messages")
    @jwt_required()
    def get_messages():
        user_id = current_user_id()

        messages = Message.query.filter(
            or_(
                Message.receiver_id == user_id,
                Message.sender_id == user_id
            )
        ).order_by(Message.created_at.desc()).all()

        result = []

        for msg in messages:
            sender = db.session.get(User, msg.sender_id)
            receiver = db.session.get(User, msg.receiver_id)
            product = db.session.get(Product, msg.product_id)

            result.append({
                "id": msg.id,
                "sender_id": msg.sender_id,
                "sender_name": sender.name if sender else "Unknown",
                "receiver_id": msg.receiver_id,
                "receiver_name": receiver.name if receiver else "Unknown",
                "product_id": msg.product_id,
                "product_title": (
                    product.title if product else "Product unavailable"
                ),
                "message": msg.message,
                "created_at": (
                    msg.created_at.isoformat()
                    if msg.created_at else None
                ),
                "type": (
                    "received"
                    if msg.receiver_id == user_id else "sent"
                )
            })

        return jsonify({"messages": result})

    # --------------------------------------------------
    # RAZORPAY
    # --------------------------------------------------

    @app.post("/api/payments/create-order")
    @jwt_required()
    def create_payment_order():
        data = request.get_json(silent=True) or {}
        order = db.session.get(Order, data.get("order_id"))

        if not order or order.buyer_id != current_user_id():
            return error("Order not found", 404)

        if order.payment_status not in ("PENDING", "FAILED") or order.order_status == "CANCELLED":
            return error("Order is not pending", 409)

        key_id = os.getenv("RAZORPAY_KEY_ID")
        secret = os.getenv("RAZORPAY_KEY_SECRET")

        if not key_id or not secret:
            return error("Razorpay test credentials are not configured", 503)

        try:
            import razorpay

            client = razorpay.Client(auth=(key_id, secret))

            razorpay_order = client.order.create({
                "amount": int(order.amount * 100),
                "currency": "INR",
                "receipt": f"market-order-{order.id}"
            })

            order.payment_reference = razorpay_order["id"]
            order.payment_status = "PENDING"
            order.status = "PENDING"
            db.session.commit()

            return jsonify({
                "razorpay_order": razorpay_order,
                "key_id": key_id
            })

        except Exception:
            app.logger.exception("Razorpay order creation failed")
            return error("Payment order creation failed")

    @app.post("/api/payments/verify")
    @jwt_required()
    def verify_payment():
        data = request.get_json(silent=True) or {}
        order = db.session.get(Order, data.get("order_id"))
        if not order or order.buyer_id != current_user_id():
            return error("Order not found", 404)
        if order.payment_status == "PAID":
            if data.get("razorpay_payment_id") == order.payment_id:
                return jsonify({"order": order.public()})
            return error("Order has already been paid", 409)
        if order.payment_status not in ("PENDING", "FAILED") or order.order_status == "CANCELLED":
            return error("Order is not awaiting payment", 409)

        key_id = os.getenv("RAZORPAY_KEY_ID")
        secret = os.getenv("RAZORPAY_KEY_SECRET")
        razorpay_order_id = str(data.get("razorpay_order_id", ""))
        payment_id = str(data.get("razorpay_payment_id", ""))
        signature = str(data.get("razorpay_signature", ""))
        if not key_id or not secret:
            return error("Razorpay credentials are not configured", 503)
        if (
            not order.payment_reference
            or razorpay_order_id != order.payment_reference
            or not payment_id
            or not signature
        ):
            return error("Payment details do not match this order", 400)

        expected_signature = hmac.new(
            secret.encode("utf-8"),
            f"{razorpay_order_id}|{payment_id}".encode("utf-8"),
            hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected_signature, signature):
            return error("Payment signature verification failed", 400)

        try:
            import razorpay

            client = razorpay.Client(auth=(key_id, secret))
            payment = client.payment.fetch(payment_id)
        except Exception:
            app.logger.exception("Razorpay payment verification failed")
            return error("Could not verify payment with Razorpay", 502)

        if (
            payment.get("order_id") != order.payment_reference
            or payment.get("status") != "captured"
            or payment.get("currency") != "INR"
            or int(payment.get("amount", -1)) != int(order.amount * 100)
        ):
            return error("Payment is not captured for the expected amount", 409)

        order.payment_status = "PAID"
        order.status = "PAID"
        order.payment_id = payment_id
        order.order_status = "CONFIRMED"
        db.session.commit()
        add_notification(
            order.seller_id,
            "order",
            f"Payment received for order #{order.id}",
            product_id=order.product_id,
            order_id=order.id
        )
        db.session.commit()
        return jsonify({"order": order.public()})

    @app.post("/api/payments/webhook")
    def razorpay_webhook():
        webhook_secret = os.getenv("RAZORPAY_WEBHOOK_SECRET")
        signature = request.headers.get("X-Razorpay-Signature", "")
        if not webhook_secret:
            return error("Razorpay webhook secret is not configured", 503)
        expected = hmac.new(
            webhook_secret.encode("utf-8"),
            request.get_data(cache=True),
            hashlib.sha256
        ).hexdigest()
        if not signature or not hmac.compare_digest(expected, signature):
            return error("Invalid webhook signature", 401)

        payload = request.get_json(silent=True) or {}
        event = payload.get("event")
        if event not in ("payment.captured", "order.paid", "payment.failed"):
            return jsonify({"message": "Event ignored"})

        payment = (
            payload.get("payload", {})
            .get("payment", {})
            .get("entity", {})
        )
        razorpay_order_id = payment.get("order_id")
        payment_id = payment.get("id")
        if not razorpay_order_id or not payment_id:
            return error("Webhook payment details are incomplete")

        order = Order.query.filter_by(
            payment_reference=razorpay_order_id
        ).with_for_update().first()
        if not order:
            return error("Marketplace order not found", 404)
        try:
            amount = int(payment.get("amount", -1))
        except (TypeError, ValueError):
            return error("Invalid webhook payment amount")
        if payment.get("currency") != "INR" or amount != int(order.amount * 100):
            return error("Webhook payment does not match the order", 409)

        if event in ("payment.captured", "order.paid"):
            if payment.get("status") != "captured":
                return error("Payment is not captured", 409)
            if order.payment_status != "PAID":
                order.payment_status = "PAID"
                order.status = "PAID"
                order.payment_id = payment_id
                if order.order_status == "PLACED":
                    order.order_status = "CONFIRMED"
                product = db.session.get(Product, order.product_id)
                if order.order_status == "CANCELLED" and product and product.status == "ACTIVE":
                    product.status = "RESERVED"
                add_notification(
                    order.seller_id,
                    "order",
                    f"Payment received for order #{order.id}",
                    product_id=order.product_id,
                    order_id=order.id
                )
                if order.order_status == "CANCELLED":
                    add_notification(
                        order.buyer_id,
                        "payment",
                        f"Payment for cancelled order #{order.id} was captured. Contact support.",
                        product_id=order.product_id,
                        order_id=order.id
                    )
        elif payment.get("status") == "failed":
            if order.payment_status != "PAID":
                notify_buyer = (
                    order.payment_status != "FAILED"
                    or order.payment_id != payment_id
                )
                order.payment_status = "FAILED"
                order.payment_id = payment_id
                if notify_buyer:
                    add_notification(
                        order.buyer_id,
                        "payment",
                        f"Payment failed for order #{order.id}. You can retry payment.",
                        product_id=order.product_id,
                        order_id=order.id
                    )
        else:
            return error("Webhook event does not match payment status", 409)

        db.session.commit()
        return jsonify({"message": "Webhook processed"})

    return app


# --------------------------------------------------
# SOCKET.IO AUTHENTICATION AND REAL-TIME EVENTS
# --------------------------------------------------

@socketio.on("connect")
def socket_connect(auth=None):
    auth = auth or {}
    token = auth.get("token")

    if not token:
        return False

    try:
        decoded = decode_token(token)
        user_id = int(decoded["sub"])
        user = db.session.get(User, user_id)
        if not user or not user.is_active:
            return False

        join_room(f"user:{user_id}")

    except Exception:
        return False


@socketio.on("send_message")
def socket_send_message(data):
    data = data or {}

    try:
        from flask import current_app

        token = (data.get("token") or "").strip()

        if not token:
            return {"error": "Authentication required"}

        decoded = decode_token(token)
        sender_id = int(decoded["sub"])

        product_id = int(data.get("product_id"))
        receiver_id = int(data.get("receiver_id"))
        message_text = str(data.get("message", "")).strip()

        product = db.session.get(Product, product_id)

        if not product or product.is_hidden:
            return {"error": "Product not found"}

        if sender_id == receiver_id:
            return {"error": "You cannot message yourself"}

        if sender_id != product.seller_id and receiver_id != product.seller_id:
            return {"error": "Invalid conversation"}

        if sender_id == product.seller_id:
            previous = Message.query.filter(
                Message.product_id == product_id,
                or_(
                    (Message.sender_id == receiver_id) &
                    (Message.receiver_id == sender_id),
                    (Message.sender_id == sender_id) &
                    (Message.receiver_id == receiver_id)
                )
            ).first()

            if not previous:
                return {"error": "The buyer has not started this conversation"}

        if not message_text or len(message_text) > 2000:
            return {"error": "Message must contain 1–2000 characters"}

        receiver = db.session.get(User, receiver_id)
        sender = db.session.get(User, sender_id)
        if not receiver or not receiver.is_active or not sender or not sender.is_active:
            return {"error": "Receiver not found"}

        new_message = Message(
            sender_id=sender_id,
            receiver_id=receiver_id,
            product_id=product_id,
            message=message_text
        )

        db.session.add(new_message)
        db.session.add(Notification(
            user_id=receiver_id,
            kind="message",
            message=f"New message from {sender.name}",
            product_id=product_id
        ))
        db.session.commit()

        payload = {
            "id": new_message.id,
            "sender_id": sender_id,
            "sender_name": sender.name,
            "receiver_id": receiver_id,
            "product_id": product_id,
            "message": message_text,
            "created_at": new_message.created_at.isoformat()
        }

        socketio.emit(
            "new_message",
            payload,
            room=f"user:{receiver_id}"
        )

        socketio.emit(
            "new_message",
            payload,
            room=f"user:{sender_id}"
        )

        return {"success": True, "data": payload}

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Socket message failed")
        return {"error": "Unable to send message"}


app = create_app()


if __name__ == "__main__":
    socketio.run(
        app,
        host="0.0.0.0",
        port=5000,
        debug=True
    )

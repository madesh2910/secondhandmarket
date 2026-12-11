
import os
import json
import hashlib
import hmac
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

from sqlalchemy import or_, case, func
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
        origins = [origin.strip() for origin in origins.split(",") if origin.strip()]
    local_dev_origins = {
        "http://localhost:5173",
        "http://127.0.0.1:5173"
    }
    if local_dev_origins.intersection(origins):
        origins = list(set(origins).union(local_dev_origins))

    CORS(app, origins=origins)
    db.init_app(app)
    jwt.init_app(app)
    socketio.init_app(app, cors_allowed_origins=origins)

    app.config.setdefault("MAX_CONTENT_LENGTH", 26 * 1024 * 1024)

    cloudinary.config(
        cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
        api_key=os.getenv("CLOUDINARY_API_KEY"),
        api_secret=os.getenv("CLOUDINARY_API_SECRET"),
        secure=True
    )

    def current_user_id():
        return int(get_jwt_identity())

    @jwt.token_in_blocklist_loader
    def inactive_user_token(_header, payload):
        try:
            user_id = int(payload["sub"])
        except (KeyError, TypeError, ValueError):
            return True

        user = db.session.get(User, user_id)
        return user is None or not user.is_active

    def error(message, code=400):
        return jsonify({"error": message}), code

    def notification_public(notification):
        return {
            "id": notification.id,
            "kind": notification.kind,
            "message": notification.message,
            "product_id": notification.product_id,
            "order_id": notification.order_id,
            "is_read": notification.is_read,
            "created_at": (
                notification.created_at.isoformat()
                if notification.created_at else None
            )
        }

    def add_notification(user_id, kind, message, product_id=None, order_id=None):
        notification = Notification(
            user_id=user_id,
            kind=kind,
            message=message,
            product_id=product_id,
            order_id=order_id
        )
        db.session.add(notification)
        db.session.flush()
        return notification

    def emit_notification(notification):
        socketio.emit(
            "new_notification",
            notification_public(notification),
            room=f"user:{notification.user_id}"
        )

    def notify_wishlist_users(product, kind, message):
        rows = Wishlist.query.filter_by(product_id=product.id).all()
        return [
            add_notification(
                row.user_id, kind, message, product_id=product.id
            )
            for row in rows
        ]

    def parse_id_list(value, field_name):
        if value in (None, ""):
            return []

        try:
            values = json.loads(value) if isinstance(value, str) else value
        except (TypeError, ValueError):
            raise ValueError(f"{field_name} must be a JSON array")

        if not isinstance(values, list):
            raise ValueError(f"{field_name} must be a JSON array")

        try:
            parsed = [int(item) for item in values]
        except (TypeError, ValueError):
            raise ValueError(f"{field_name} must contain image IDs")

        if len(parsed) != len(set(parsed)):
            raise ValueError(f"{field_name} cannot contain duplicate IDs")

        return parsed

    def parse_bool(value, field_name):
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in ("true", "1", "yes"):
                return True
            if normalized in ("false", "0", "no"):
                return False
        raise ValueError(f"{field_name} must be true or false")

    def is_supported_image(image, extension):
        header = image.stream.read(12)
        image.stream.seek(0)

        if header.startswith(b"\xff\xd8\xff"):
            return extension in {"jpg", "jpeg"}
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            return extension == "png"
        if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
            return extension == "webp"
        return False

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

            if file_size == 0 or not is_supported_image(image, extension):
                return None, "The uploaded file is not a valid JPG, PNG or WEBP image"

            if file_size > 5 * 1024 * 1024:
                return None, "Each image must be 5 MB or smaller"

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
        for index, url in enumerate(urls):
            product.images.append(
                ProductImage(
                    image_url=url,
                    sort_order=len(product.images) + index
                )
            )

        if urls and not product.image_url:
            product.image_url = urls[0]

    def product_public(product):
        item = product.public()
        item["seller"] = {
            "id": product.seller.id,
            "name": product.seller.name,
            "city": product.seller.city or "Not provided",
            "is_online": product.seller.is_online
        } if product.seller else None
        return item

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

    def save_message(sender_id, product_id, receiver_id, message_text):
        product = db.session.get(Product, product_id)

        if not product:
            return None, "Product not found", 404

        if not message_text:
            return None, "Message cannot be empty", 400

        if len(message_text) > 2000:
            return None, "Message is too long", 400

        if sender_id == receiver_id:
            return None, "You cannot message yourself", 400

        receiver = db.session.get(User, receiver_id)

        if not receiver:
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
        notification = add_notification(
            receiver_id,
            "message",
            f"New message about {product.title}",
            product_id=product_id
        )
        db.session.commit()
        emit_notification(notification)

        payload = message_public(new_message)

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

        required = ["name", "email", "password"]

        if any(not str(data.get(k, "")).strip() for k in required):
            return error("name, email and password are required")

        name = str(data["name"]).strip()
        email = str(data["email"]).strip().lower()
        password = str(data["password"])

        if len(password) < 8:
            return error("Password must contain at least 8 characters")

        if len(email) > 190 or "@" not in email:
            return error("Enter a valid email address")

        if len(password) > 128:
            return error("Password must be 128 characters or fewer")

        if len(name) > 120:
            return error("Name must be 120 characters or fewer")

        phone = str(data.get("phone") or "").strip()
        city = str(data.get("city") or "").strip()
        if len(phone) > 30 or len(city) > 100:
            return error("Phone or city is too long")

        if User.query.filter_by(email=email).first():
            return error("Email already registered", 409)

        user = User(
            name=name,
            email=email,
            phone=phone or None,
            city=city or None,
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

        if not user or not user.is_active or not user.check_password(str(data.get("password") or "")):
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
                    p.status == "ACTIVE" and not p.is_hidden
                    for p in selling_products
                ),
                "sold_listings": sum(
                    p.status == "SOLD" for p in selling_products
                ),
                "products_bought": sum(
                    o.status == "PAID" for o in purchase_orders
                ),
                "pending_purchases": sum(
                    o.status == "PENDING" for o in purchase_orders
                ),
                "completed_sales": sum(
                    o.status == "PAID" for o in sales_orders
                ),
                "pending_sales": sum(
                    o.status == "PENDING" for o in sales_orders
                ),
                "wishlist_count": len(wishlist_products),
                "total_views": sum(p.view_count or 0 for p in selling_products),
                "total_sales": float(sum(
                    (o.amount for o in sales_orders if o.status == "PAID"),
                    Decimal("0")
                )),
                "seller_rating": (
                    round(float(db.session.query(func.avg(Review.rating)).filter_by(
                        seller_id=uid
                    ).scalar()), 2)
                    if db.session.query(Review.id).filter_by(seller_id=uid).first()
                    else None
                )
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

            if not name:
                return error("Name cannot be empty")
            if len(name) > 120:
                return error("Name must be 120 characters or fewer")

            user.name = name

        if "phone" in data:
            phone = str(data["phone"] or "").strip()
            if len(phone) > 30:
                return error("Phone must be 30 characters or fewer")
            user.phone = phone or None

        if "city" in data:
            city = str(data["city"] or "").strip()
            if len(city) > 100:
                return error("City must be 100 characters or fewer")
            user.city = city or None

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

    def require_admin():
        user = db.session.get(User, current_user_id())

        if not user or user.role != "ADMIN":
            return None

        return user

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

            category.name = name

        if "is_active" in data:
            try:
                category.is_active = parse_bool(data["is_active"], "is_active")
            except ValueError as exc:
                return error(str(exc))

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
            term = f"%{search}%"

            q = q.filter(or_(
                Product.title.ilike(term),
                Product.description.ilike(term),
                Product.category.ilike(term),
                Product.city.ilike(term)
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
            result.append(product_public(product))

        return jsonify({"products": result})

    @app.get("/api/products/recent")
    def recent_products():
        requested_ids = request.args.get("ids")
        if requested_ids:
            try:
                ids = [int(value) for value in requested_ids.split(",") if value.strip()]
            except ValueError:
                return error("Recently viewed IDs must be integers")

            ids = list(dict.fromkeys(ids))[:8]
            if any(product_id <= 0 for product_id in ids):
                return error("Recently viewed IDs must be positive")

            found = Product.query.filter(
                Product.id.in_(ids),
                Product.is_hidden.is_(False)
            ).all()
            products_by_id = {product.id: product for product in found}
            products = [
                products_by_id[product_id]
                for product_id in ids if product_id in products_by_id
            ]
        else:
            products = Product.query.filter_by(
                status="ACTIVE",
                is_hidden=False
            ).order_by(
                Product.created_at.desc()
            ).limit(8).all()

        return jsonify({
            "products": [product_public(product) for product in products]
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

        field_limits = {
            "title": 180,
            "description": 10000,
            "category": 100,
            "city": 100
        }
        for field, maximum in field_limits.items():
            if len(str(data.get(field, "")).strip()) > maximum:
                return error(f"{field.replace('_', ' ').capitalize()} must be {maximum} characters or fewer")

        try:
            price = Decimal(str(data["price"]))

            if not price.is_finite() or price <= 0 or price > Decimal("9999999999.99"):
                return error("Price must be between 0.01 and 9999999999.99")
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
            category=data["category"].strip(),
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
            (Product.city == product.city).desc(),
            func.abs(Product.price - product.price).asc(),
            Product.created_at.desc()
        ).limit(4).all()

        product_data = product_public(product)
        review_rows = Review.query.filter_by(
            product_id=product_id
        ).order_by(Review.created_at.desc()).limit(10).all()
        product_rating = db.session.query(
            func.avg(Review.rating),
            func.count(Review.id)
        ).filter_by(product_id=product_id).one()
        seller_rating = db.session.query(
            func.avg(Review.rating),
            func.count(Review.id)
        ).filter_by(seller_id=product.seller_id).one()
        product_data["rating"] = {
            "average": round(float(product_rating[0]), 2) if product_rating[0] else None,
            "count": product_rating[1]
        }
        product_data["seller_rating"] = {
            "average": round(float(seller_rating[0]), 2) if seller_rating[0] else None,
            "count": seller_rating[1]
        }
        product_data["reviews"] = [
            {
                "id": review.id,
                "rating": review.rating,
                "comment": review.comment,
                "reviewer_name": review.reviewer.name if review.reviewer else "Buyer",
                "created_at": review.created_at.isoformat() if review.created_at else None
            }
            for review in review_rows
        ]
        related_data = [product_public(p) for p in related]
        product_data["related_products"] = related_data

        return jsonify({
            "product": product_data,
            "related_products": related_data
        })

    # --------------------------------------------------
    # UPDATE PRODUCT
    # --------------------------------------------------

    @app.put("/api/products/<int:product_id>")
    @jwt_required()
    def update_product(product_id):
        product = db.session.get(Product, product_id)

        if not product:
            return error("Product not found", 404)

        if product.seller_id != current_user_id():
            return error("Not authorized", 403)

        if request.content_type and "multipart/form-data" in request.content_type:
            data = request.form
        else:
            data = request.get_json(silent=True) or {}

        if product.status == "SOLD":
            return error("Sold listings cannot be edited", 409)

        if product.status == "RESERVED" and any(
            field in data for field in (
                "title", "description", "category", "city", "price",
                "item_condition", "attributes", "image_url",
                "remove_image_ids", "remove_legacy_image"
            )
        ):
            return error("Only availability can be changed while a listing is reserved", 409)

        original_price = Decimal(str(product.price))
        field_limits = {
            "title": 180,
            "description": 10000,
            "category": 100,
            "city": 100
        }
        for field in ("title", "description", "category", "city"):
            if field in data:
                value = str(data[field]).strip()

                if not value:
                    return error(f"{field} cannot be empty")
                if len(value) > field_limits[field]:
                    return error(
                        f"{field.replace('_', ' ').capitalize()} must be "
                        f"{field_limits[field]} characters or fewer"
                    )

                setattr(product, field, value)

        if "price" in data:
            try:
                price = Decimal(str(data["price"]))

                if not price.is_finite() or price <= 0 or price > Decimal("9999999999.99"):
                    return error("Price must be between 0.01 and 9999999999.99")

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
            return error("Upload an image file instead of setting an image URL")

        try:
            remove_image_ids = parse_id_list(
                data.get("remove_image_ids"), "remove_image_ids"
            )
            remove_legacy_image = parse_bool(
                data.get("remove_legacy_image", False),
                "remove_legacy_image"
            )
        except ValueError as exc:
            return error(str(exc))

        image_map = {image.id: image for image in product.images}
        if any(image_id not in image_map for image_id in remove_image_ids):
            return error("One or more image IDs do not belong to this listing")

        uploaded_urls = []
        if request.files:
            urls, upload_error = upload_product_images()

            if upload_error:
                return error(upload_error)

            removed_count = len(remove_image_ids)
            remaining_count = len(product.images) - removed_count
            if product.image_url and all(
                image.image_url != product.image_url for image in product.images
            ) and not remove_legacy_image:
                remaining_count += 1

            if remaining_count + len(urls) > 5:
                return error("A listing can have a maximum of 5 images")

            uploaded_urls = urls

        old_status = product.status
        requested_status = data.get("status")
        if requested_status not in (None, ""):
            if requested_status not in ("ACTIVE", "RESERVED", "SOLD"):
                return error("Status must be ACTIVE, RESERVED or SOLD")
            if product.status == "SOLD" and requested_status != "SOLD":
                return error("Sold listings cannot be reopened")
            if product.status == "RESERVED" and requested_status == "ACTIVE":
                pending_order = Order.query.filter(
                    Order.product_id == product.id,
                    Order.order_status.in_(("PLACED", "CONFIRMED", "SHIPPED"))
                ).first()
                if pending_order:
                    return error("Cancel the active order before reopening this listing", 409)
            product.status = requested_status

        for image_id in remove_image_ids:
            db.session.delete(image_map[image_id])

        if remove_legacy_image:
            product.image_url = None

        if uploaded_urls:
            add_product_images(product, uploaded_urls)

        db.session.flush()
        remaining_images = sorted(
            [image for image in product.images if image.id not in remove_image_ids],
            key=lambda image: (image.sort_order, image.id or 0)
        )
        for position, image in enumerate(remaining_images):
            image.sort_order = position

        remaining_urls = [image.image_url for image in remaining_images]
        removed_urls = {
            image_map[image_id].image_url for image_id in remove_image_ids
        }
        if remove_legacy_image or product.image_url in removed_urls:
            product.image_url = remaining_urls[0] if remaining_urls else None
        elif not product.image_url and remaining_urls:
            product.image_url = remaining_urls[0]

        status_notifications = []
        if old_status != product.status:
            status_notifications = notify_wishlist_users(
                product,
                "availability",
                f"{product.title} is now {product.status.lower()}."
            )

        if "price" in data and product.price < original_price:
            status_notifications.extend(notify_wishlist_users(
                product,
                "price_drop",
                f"The price of {product.title} has been reduced."
            ))

        db.session.commit()
        for notification in status_notifications:
            emit_notification(notification)

        return jsonify({"product": product_public(product)})

    @app.delete("/api/products/<int:product_id>")
    @jwt_required()
    def delete_product(product_id):
        product = db.session.get(Product, product_id)

        if not product:
            return error("Product not found", 404)

        if product.seller_id != current_user_id():
            return error("Not authorized", 403)

        if product.status != "ACTIVE":
            return error("Only active listings can be removed", 409)

        product.is_hidden = True
        db.session.commit()

        return jsonify({"message": "Listing removed from public view"})

    @app.post("/api/products/<int:product_id>/restore")
    @jwt_required()
    def restore_product(product_id):
        product = db.session.get(Product, product_id)
        if not product:
            return error("Product not found", 404)
        if product.seller_id != current_user_id():
            return error("Not authorized", 403)
        if product.status != "ACTIVE":
            return error("Only active listings can be restored", 409)
        product.is_hidden = False
        db.session.commit()
        return jsonify({"product": product_public(product)})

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

        existing = Wishlist.query.filter_by(
            user_id=current_user_id(),
            product_id=product_id
        ).first()
        if existing:
            return jsonify({"message": "Product is already in your wishlist"})

        try:
            db.session.add(Wishlist(
                user_id=current_user_id(),
                product_id=product_id
            ))
            notification = add_notification(
                product.seller_id,
                "wishlist",
                "A buyer added your listing to their wishlist.",
                product_id=product_id
            )
            db.session.commit()
            emit_notification(notification)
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
        product_id = data.get("product_id")
        if isinstance(product_id, bool) or (
            isinstance(product_id, float) and not product_id.is_integer()
        ):
            return error("A valid product_id is required")
        try:
            product_id = int(product_id)
        except (TypeError, ValueError):
            return error("A valid product_id is required")

        product = Product.query.filter_by(
            id=product_id,
            is_hidden=False
        ).with_for_update().first()

        if not product:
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
            status="PENDING",
            order_status="PLACED",
            payment_status="PENDING"
        )

        db.session.add(order)
        notification = add_notification(
            product.seller_id,
            "order",
            f"A buyer placed an order for {product.title}.",
            product_id=product.id
        )
        wishlist_notifications = notify_wishlist_users(
            product,
            "availability",
            f"{product.title} has been reserved."
        )
        db.session.commit()
        emit_notification(notification)
        for wishlist_notification in wishlist_notifications:
            emit_notification(wishlist_notification)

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
                "has_reviewed": (
                    Review.query.filter_by(
                        order_id=order.id,
                        reviewer_id=uid
                    ).first() is not None
                    if order.buyer_id == uid else False
                ),
                "order_type": (
                    "purchase" if order.buyer_id == uid else "sale"
                )
            })

        return jsonify({"orders": orders})

    @app.patch("/api/orders/<int:order_id>/status")
    @jwt_required()
    def update_order_status(order_id):
        order = db.session.get(Order, order_id)
        if not order:
            return error("Order not found", 404)
        if order.seller_id != current_user_id():
            return error("Only the seller can update this order", 403)

        data = request.get_json(silent=True) or {}
        next_status = str(data.get("order_status", "")).strip().upper()
        allowed_transitions = {
            "PLACED": {"CONFIRMED"},
            "CONFIRMED": {"SHIPPED"},
            "SHIPPED": {"DELIVERED"}
        }
        if next_status not in allowed_transitions.get(order.order_status, set()):
            return error("Invalid order status transition", 409)
        if next_status in ("SHIPPED", "DELIVERED") and order.payment_status != "PAID":
            return error("Verify payment before shipping the order", 409)

        tracking_number = str(data.get("tracking_number") or "").strip()
        if next_status == "SHIPPED" and not tracking_number:
            return error("A tracking number is required before shipping")
        if len(tracking_number) > 120:
            return error("Tracking number must be 120 characters or fewer")

        order.order_status = next_status
        if tracking_number:
            order.tracking_number = tracking_number

        product = db.session.get(Product, order.product_id)
        wishlist_notifications = []
        if next_status == "DELIVERED" and product:
            product.status = "SOLD"
            wishlist_notifications = notify_wishlist_users(
                product,
                "availability",
                f"{product.title} has been sold."
            )

        notification = add_notification(
            order.buyer_id,
            "order",
            f"Order #{order.id} is now {next_status.lower()}.",
            product_id=order.product_id,
            order_id=order.id
        )
        db.session.commit()
        emit_notification(notification)
        for wishlist_notification in wishlist_notifications:
            emit_notification(wishlist_notification)

        return jsonify({"order": order.public()})

    @app.post("/api/orders/<int:order_id>/cancel")
    @jwt_required()
    def cancel_order(order_id):
        order = db.session.get(Order, order_id)
        if not order:
            return error("Order not found", 404)
        user_id = current_user_id()
        if user_id not in (order.buyer_id, order.seller_id):
            return error("Not authorized", 403)
        if order.order_status not in ("PLACED", "CONFIRMED"):
            return error("This order can no longer be cancelled", 409)
        if order.payment_status == "PAID":
            return error("Paid orders require a verified refund before cancellation", 409)

        order.order_status = "CANCELLED"
        order.status = "CANCELLED"
        product = db.session.get(Product, order.product_id)
        if product and product.status == "RESERVED":
            other_open_order = Order.query.filter(
                Order.product_id == order.product_id,
                Order.id != order.id,
                Order.order_status.in_(("PLACED", "CONFIRMED", "SHIPPED"))
            ).first()
            if not other_open_order:
                product.status = "ACTIVE"
                wishlist_notifications = notify_wishlist_users(
                    product,
                    "availability",
                    f"{product.title} is available again."
                )
            else:
                wishlist_notifications = []
        else:
            wishlist_notifications = []

        other_user_id = order.seller_id if user_id == order.buyer_id else order.buyer_id
        notification = add_notification(
            other_user_id,
            "order",
            f"Order #{order.id} was cancelled.",
            product_id=order.product_id,
            order_id=order.id
        )
        db.session.commit()
        emit_notification(notification)
        for wishlist_notification in wishlist_notifications:
            emit_notification(wishlist_notification)

        return jsonify({"order": order.public()})

    @app.post("/api/orders/<int:order_id>/reviews")
    @jwt_required()
    def create_review(order_id):
        order = db.session.get(Order, order_id)
        if not order or order.buyer_id != current_user_id():
            return error("Order not found", 404)
        if order.order_status != "DELIVERED":
            return error("You can review an order after it is delivered", 409)
        if order.payment_status != "PAID":
            return error("Only verified paid orders can be reviewed", 409)
        if Review.query.filter_by(
            order_id=order.id,
            reviewer_id=current_user_id()
        ).first():
            return error("This order has already been reviewed", 409)

        data = request.get_json(silent=True) or {}
        raw_rating = data.get("rating")
        if isinstance(raw_rating, bool) or (
            isinstance(raw_rating, float) and not raw_rating.is_integer()
        ):
            return error("Rating must be a whole number from 1 to 5")
        try:
            rating = int(raw_rating)
        except (TypeError, ValueError):
            return error("Rating must be a whole number from 1 to 5")
        if rating < 1 or rating > 5:
            return error("Rating must be a whole number from 1 to 5")

        comment = str(data.get("comment") or "").strip()
        if len(comment) > 1000:
            return error("Review must be 1000 characters or fewer")

        review = Review(
            order_id=order.id,
            product_id=order.product_id,
            reviewer_id=current_user_id(),
            seller_id=order.seller_id,
            rating=rating,
            comment=comment
        )
        db.session.add(review)
        notification = add_notification(
            order.seller_id,
            "review",
            f"You received a {rating}-star review.",
            product_id=order.product_id,
            order_id=order.id
        )
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return error("This order has already been reviewed", 409)
        emit_notification(notification)

        return jsonify({"review": {
            "id": review.id,
            "rating": review.rating,
            "comment": review.comment
        }}), 201

    @app.post("/api/products/<int:product_id>/reports")
    @jwt_required()
    def report_product(product_id):
        product = db.session.get(Product, product_id)
        if not product or product.is_hidden:
            return error("Product not found", 404)
        if product.seller_id == current_user_id():
            return error("You cannot report your own listing")

        data = request.get_json(silent=True) or {}
        reason = str(data.get("reason") or "").strip()
        details = str(data.get("details") or "").strip()
        allowed_reasons = {
            "SCAM", "PROHIBITED", "DUPLICATE", "MISLEADING", "OTHER"
        }
        if reason not in allowed_reasons:
            return error("Choose a valid report reason")
        if len(details) > 1000:
            return error("Report details must be 1000 characters or fewer")
        existing = ProductReport.query.filter_by(
            product_id=product_id,
            reporter_id=current_user_id(),
            status="OPEN"
        ).first()
        if existing:
            return error("You already have an open report for this product", 409)

        report = ProductReport(
            product_id=product_id,
            reporter_id=current_user_id(),
            reason=reason,
            details=details
        )
        db.session.add(report)
        db.session.flush()
        admin_notifications = [
            add_notification(
                admin.id,
                "report",
                f"A product report was submitted for {product.title}.",
                product_id=product_id
            )
            for admin in User.query.filter_by(role="ADMIN", is_active=True).all()
        ]
        db.session.commit()
        for notification in admin_notifications:
            emit_notification(notification)

        return jsonify({"message": "Report submitted for review"}), 201

    @app.get("/api/notifications")
    @jwt_required()
    def list_notifications():
        user_id = current_user_id()
        rows = Notification.query.filter_by(
            user_id=user_id
        ).order_by(Notification.created_at.desc()).limit(50).all()
        unread_count = Notification.query.filter_by(
            user_id=user_id,
            is_read=False
        ).count()
        return jsonify({
            "notifications": [notification_public(row) for row in rows],
            "unread_count": unread_count
        })

    @app.patch("/api/notifications/<int:notification_id>")
    @jwt_required()
    def mark_notification_read(notification_id):
        notification = db.session.get(Notification, notification_id)
        if not notification or notification.user_id != current_user_id():
            return error("Notification not found", 404)
        notification.is_read = True
        db.session.commit()
        return jsonify({"notification": notification_public(notification)})

    @app.post("/api/notifications/read-all")
    @jwt_required()
    def mark_all_notifications_read():
        Notification.query.filter_by(
            user_id=current_user_id(),
            is_read=False
        ).update({"is_read": True}, synchronize_session=False)
        db.session.commit()
        return jsonify({"message": "Notifications marked as read"})

    # --------------------------------------------------
    # ADMIN MANAGEMENT
    # --------------------------------------------------

    @app.get("/api/admin/dashboard")
    @jwt_required()
    def admin_dashboard():
        if not require_admin():
            return error("Admin access required", 403)

        return jsonify({
            "users": User.query.count(),
            "active_users": User.query.filter_by(is_active=True).count(),
            "products": Product.query.count(),
            "active_products": Product.query.filter_by(
                status="ACTIVE",
                is_hidden=False
            ).count(),
            "open_reports": ProductReport.query.filter_by(status="OPEN").count(),
            "orders": Order.query.count(),
            "paid_orders": Order.query.filter_by(payment_status="PAID").count()
        })

    @app.get("/api/admin/categories")
    @jwt_required()
    def admin_categories():
        if not require_admin():
            return error("Admin access required", 403)
        categories = Category.query.order_by(Category.name.asc()).all()
        return jsonify({"categories": [category.public() for category in categories]})

    @app.get("/api/admin/users")
    @jwt_required()
    def admin_users():
        if not require_admin():
            return error("Admin access required", 403)

        users = User.query.order_by(User.created_at.desc()).limit(500).all()
        return jsonify({"users": [{
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "city": user.city,
            "role": user.role,
            "is_active": user.is_active,
            "created_at": user.created_at.isoformat() if user.created_at else None
        } for user in users]})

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
            role = str(data["role"]).strip().upper()
            if role not in ("USER", "ADMIN"):
                return error("Role must be USER or ADMIN")
            if user.id == admin.id and role != "ADMIN":
                return error("You cannot remove your own admin role", 409)
            user.role = role

        if "is_active" in data:
            try:
                is_active = parse_bool(data["is_active"], "is_active")
            except ValueError as exc:
                return error(str(exc))
            if user.id == admin.id and not is_active:
                return error("You cannot deactivate your own account", 409)
            user.is_active = is_active

        db.session.commit()
        return jsonify({"user": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role,
            "is_active": user.is_active
        }})

    @app.get("/api/admin/products")
    @jwt_required()
    def admin_products():
        if not require_admin():
            return error("Admin access required", 403)
        products = Product.query.order_by(Product.created_at.desc()).limit(500).all()
        return jsonify({"products": [product_public(product) for product in products]})

    @app.patch("/api/admin/products/<int:product_id>")
    @jwt_required()
    def admin_update_product(product_id):
        if not require_admin():
            return error("Admin access required", 403)
        product = db.session.get(Product, product_id)
        if not product:
            return error("Product not found", 404)

        data = request.get_json(silent=True) or {}
        old_status = product.status
        old_hidden = product.is_hidden
        if "status" in data:
            status = str(data["status"]).strip().upper()
            if status not in ("ACTIVE", "RESERVED", "SOLD"):
                return error("Status must be ACTIVE, RESERVED or SOLD")
            if status == "ACTIVE" and Order.query.filter(
                Order.product_id == product.id,
                Order.order_status.in_(("PLACED", "CONFIRMED", "SHIPPED"))
            ).first():
                return error("Cancel the active order before reopening this listing", 409)
            product.status = status

        if "is_hidden" in data:
            try:
                product.is_hidden = parse_bool(data["is_hidden"], "is_hidden")
            except ValueError as exc:
                return error(str(exc))

        notifications = []
        if product.status != old_status:
            notifications.extend(notify_wishlist_users(
                product,
                "availability",
                f"{product.title} is now {product.status.lower()}."
            ))
        elif product.is_hidden != old_hidden:
            visibility = "no longer available" if product.is_hidden else "available again"
            notifications.extend(notify_wishlist_users(
                product,
                "availability",
                f"{product.title} is {visibility}."
            ))
        db.session.commit()
        for notification in notifications:
            emit_notification(notification)
        return jsonify({"product": product_public(product)})

    @app.get("/api/admin/reports")
    @jwt_required()
    def admin_reports():
        if not require_admin():
            return error("Admin access required", 403)
        reports = ProductReport.query.order_by(
            ProductReport.created_at.desc()
        ).limit(500).all()
        return jsonify({"reports": [{
            "id": report.id,
            "product_id": report.product_id,
            "product_title": report.product.title if report.product else "Unavailable",
            "reporter_id": report.reporter_id,
            "reporter_name": report.reporter.name if report.reporter else "Unavailable",
            "reason": report.reason,
            "details": report.details,
            "status": report.status,
            "created_at": report.created_at.isoformat() if report.created_at else None
        } for report in reports]})

    @app.patch("/api/admin/reports/<int:report_id>")
    @jwt_required()
    def admin_update_report(report_id):
        if not require_admin():
            return error("Admin access required", 403)
        report = db.session.get(ProductReport, report_id)
        if not report:
            return error("Report not found", 404)
        data = request.get_json(silent=True) or {}
        status = str(data.get("status", "")).strip().upper()
        if status not in ("OPEN", "REVIEWED", "RESOLVED", "DISMISSED"):
            return error("Invalid report status")
        report.status = status
        notification = add_notification(
            report.reporter_id,
            "report",
            f"Your report for {report.product.title if report.product else 'a product'} is {status.lower()}."
        )
        db.session.commit()
        emit_notification(notification)
        return jsonify({"id": report.id, "status": report.status})

    @app.get("/api/admin/orders")
    @jwt_required()
    def admin_orders():
        if not require_admin():
            return error("Admin access required", 403)
        orders = Order.query.order_by(Order.created_at.desc()).limit(500).all()
        return jsonify({"orders": [order.public() for order in orders]})

    # --------------------------------------------------
    # IMAGE UPLOAD ENDPOINT
    # --------------------------------------------------

    @app.post("/api/uploads/image")
    @jwt_required()
    def upload_image():
        images = request.files.getlist("images")
        if not images and request.files.get("image"):
            images = [request.files.get("image")]
        if not images:
            return error("Image file is required")

        urls, upload_error = upload_product_images()

        if upload_error:
            return error(upload_error)

        return jsonify({
            "image_url": urls[0] if urls else None,
            "image_urls": urls
        }), 201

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
        raw_order_id = data.get("order_id")
        if isinstance(raw_order_id, bool) or (
            isinstance(raw_order_id, float) and not raw_order_id.is_integer()
        ):
            return error("A valid order_id is required")
        try:
            order_id = int(raw_order_id)
        except (TypeError, ValueError):
            return error("A valid order_id is required")
        order = db.session.get(Order, order_id)

        if not order or order.buyer_id != current_user_id():
            return error("Order not found", 404)

        if order.status != "PENDING" or order.payment_status != "PENDING":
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
        raw_order_id = data.get("order_id")
        if isinstance(raw_order_id, bool) or (
            isinstance(raw_order_id, float) and not raw_order_id.is_integer()
        ):
            return error("A valid order_id is required")
        try:
            order_id = int(raw_order_id)
        except (TypeError, ValueError):
            return error("A valid order_id is required")

        order = db.session.get(Order, order_id)
        if not order or order.buyer_id != current_user_id():
            return error("Order not found", 404)
        if order.status == "CANCELLED" or order.order_status == "CANCELLED":
            return error("Cancelled orders cannot be paid", 409)

        payment_id = str(data.get("razorpay_payment_id") or "").strip()
        signature = str(data.get("razorpay_signature") or "").strip()
        secret = os.getenv("RAZORPAY_KEY_SECRET")
        if not order.payment_reference or not payment_id or not signature or not secret:
            return error("Payment verification details are incomplete")
        if len(payment_id) > 120 or len(signature) != 64:
            return error("Payment verification details are invalid")
        try:
            bytes.fromhex(signature)
        except ValueError:
            return error("Payment signature must be hexadecimal")

        signed_payload = f"{order.payment_reference}|{payment_id}".encode("utf-8")
        expected_signature = hmac.new(
            secret.encode("utf-8"),
            signed_payload,
            hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected_signature, signature):
            return error("Payment signature verification failed", 400)

        if order.payment_status != "PAID":
            key_id = os.getenv("RAZORPAY_KEY_ID")
            if not key_id:
                return error("Razorpay credentials are not configured", 503)
            try:
                import razorpay

                client = razorpay.Client(auth=(key_id, secret))
                provider_payment = client.payment.fetch(payment_id)
            except Exception:
                app.logger.exception("Razorpay payment status lookup failed")
                return error("Payment status could not be verified. Please retry.", 503)

            expected_amount = int(order.amount * 100)
            if (
                provider_payment.get("order_id") != order.payment_reference
                or provider_payment.get("amount") != expected_amount
                or provider_payment.get("status") != "captured"
            ):
                return error("Payment has not been captured for this order", 409)

        if order.payment_status == "PAID":
            if order.payment_id == payment_id:
                return jsonify({"order": order.public(), "verified": True})
            return error("A different payment is already recorded for this order", 409)

        order.payment_status = "PAID"
        order.status = "PAID"
        order.payment_id = payment_id
        notification = add_notification(
            order.seller_id,
            "payment",
            f"Payment for order #{order.id} was verified.",
            product_id=order.product_id,
            order_id=order.id
        )
        db.session.commit()
        emit_notification(notification)
        return jsonify({"order": order.public(), "verified": True})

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
        sender = db.session.get(User, sender_id)
        if not sender or not sender.is_active:
            return {"error": "Account is inactive"}

        product_id = int(data.get("product_id"))
        receiver_id = int(data.get("receiver_id"))
        message_text = str(data.get("message", "")).strip()

        product = db.session.get(Product, product_id)

        if not product:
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

        if not db.session.get(User, receiver_id):
            return {"error": "Receiver not found"}

        new_message = Message(
            sender_id=sender_id,
            receiver_id=receiver_id,
            product_id=product_id,
            message=message_text
        )

        db.session.add(new_message)
        notification = Notification(
            user_id=receiver_id,
            kind="message",
            message=f"New message about {product.title}",
            product_id=product_id
        )
        db.session.add(notification)
        db.session.commit()

        payload = {
            "id": new_message.id,
            "sender_id": sender_id,
            "sender_name": db.session.get(User, sender_id).name,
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
        socketio.emit(
            "new_notification",
            {
                "id": notification.id,
                "kind": notification.kind,
                "message": notification.message,
                "product_id": notification.product_id,
                "order_id": notification.order_id,
                "is_read": notification.is_read,
                "created_at": (
                    notification.created_at.isoformat()
                    if notification.created_at else None
                )
            },
            room=f"user:{receiver_id}"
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

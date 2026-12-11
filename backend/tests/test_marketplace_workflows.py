import hashlib
import hmac
from datetime import datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

import pytest

from app import create_app
from extensions import db, socketio
from migrate_features import upgrade_schema
from models import Order, Product, User


@pytest.fixture
def app():
    test_app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "JWT_SECRET_KEY": "test-signing-key-that-is-at-least-32-bytes",
        "CORS_ORIGINS": "*"
    })
    with test_app.app_context():
        upgrade_schema()
    return test_app


@pytest.fixture
def client(app):
    return app.test_client()


def register(client, email, name):
    response = client.post("/api/auth/register", json={
        "name": name,
        "email": email,
        "password": "safe-test-password"
    })
    assert response.status_code == 201
    return response.json["access_token"]


def listing_form(title="Used bicycle", city="Pune"):
    return {
        "title": title,
        "description": "Good condition, ready to use",
        "category": "Vehicles",
        "item_condition": "GOOD",
        "price": "2500",
        "city": city
    }


def create_listing(client, token, title="Used bicycle", city="Pune"):
    response = client.post(
        "/api/products",
        data=listing_form(title, city),
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 201
    return response.json["product"]


def test_recently_viewed_lookup_does_not_increment_product_views(client):
    token = register(client, "seller@example.test", "Seller")
    product = create_listing(client, token)

    response = client.get(f"/api/products/recent?ids={product['id']}")
    assert response.status_code == 200
    assert response.json["products"][0]["id"] == product["id"]
    assert response.json["products"][0]["view_count"] == 0

    detail = client.get(f"/api/products/{product['id']}")
    assert detail.status_code == 200
    assert detail.json["product"]["view_count"] == 1


def test_recently_viewed_includes_reserved_listing_without_enabling_purchase(client):
    seller_token = register(client, "seller@example.test", "Seller")
    buyer_token = register(client, "buyer@example.test", "Buyer")
    product = create_listing(client, seller_token)
    reserved = client.put(
        f"/api/products/{product['id']}",
        json={"status": "RESERVED"},
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert reserved.status_code == 200

    recent = client.get(f"/api/products/recent?ids={product['id']}")
    assert recent.status_code == 200
    assert recent.json["products"][0]["status"] == "RESERVED"
    purchase = client.post(
        "/api/orders",
        json={"product_id": product["id"]},
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert purchase.status_code == 409


def test_multiple_upload_and_owner_can_remove_listing_image(client, monkeypatch):
    monkeypatch.setenv("CLOUDINARY_CLOUD_NAME", "test-cloud")
    uploaded = []

    def fake_upload(image, **_kwargs):
        uploaded.append(image.filename)
        return {"secure_url": f"https://images.example.test/{image.filename}"}

    monkeypatch.setattr("cloudinary.uploader.upload", fake_upload)
    token = register(client, "seller@example.test", "Seller")
    data = listing_form()
    data["images"] = [
        (BytesIO(b"\x89PNG\r\n\x1a\nfirst-png"), "first.png"),
        (BytesIO(b"\x89PNG\r\n\x1a\nsecond-png"), "second.png")
    ]
    response = client.post(
        "/api/products",
        data=data,
        content_type="multipart/form-data",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 201
    product = response.json["product"]
    assert uploaded == ["first.png", "second.png"]
    assert len(product["image_items"]) == 2

    update = client.put(
        f"/api/products/{product['id']}",
        json={"remove_image_ids": [product["image_items"][0]["id"]]},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert update.status_code == 200
    assert update.json["product"]["images"] == [
        "https://images.example.test/second.png"
    ]


def test_invalid_image_bytes_are_rejected_before_cloud_upload(client, monkeypatch):
    monkeypatch.setenv("CLOUDINARY_CLOUD_NAME", "test-cloud")
    monkeypatch.setattr(
        "cloudinary.uploader.upload",
        lambda *_args, **_kwargs: pytest.fail("invalid image reached Cloudinary")
    )
    token = register(client, "seller@example.test", "Seller")
    data = listing_form()
    data["images"] = [(BytesIO(b"not an image"), "fake.png")]

    response = client.post(
        "/api/products",
        data=data,
        content_type="multipart/form-data",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 400
    assert "valid" in response.json["error"]


def test_listing_location_is_not_replaced_by_seller_profile_city(client):
    token = register(client, "seller@example.test", "Seller")
    with client.application.app_context():
        user = User.query.filter_by(email="seller@example.test").first()
        user.city = "Chennai"
        db.session.commit()

    product = create_listing(client, token, city="Pune")
    response = client.get(f"/api/products/{product['id']}")
    assert response.json["product"]["city"] == "Pune"
    assert response.json["product"]["seller"]["city"] == "Chennai"


def test_order_lifecycle_payment_verification_and_review(client, app, monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "test-razorpay-secret")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "test-key-id")
    seller_token = register(client, "seller@example.test", "Seller")
    buyer_token = register(client, "buyer@example.test", "Buyer")
    product = create_listing(client, seller_token)

    created = client.post(
        "/api/orders",
        json={"product_id": product["id"]},
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert created.status_code == 201
    order_id = created.json["order"]["id"]

    with app.app_context():
        order = db.session.get(Order, order_id)
        order.payment_reference = "order_test_123"
        db.session.commit()

    payment_id = "pay_test_123"
    monkeypatch.setattr(
        "razorpay.Client",
        lambda auth: SimpleNamespace(
            payment=SimpleNamespace(fetch=lambda _payment_id: {
                "order_id": "order_test_123",
                "amount": 250000,
                "status": "captured"
            })
        )
    )
    signature = hmac.new(
        b"test-razorpay-secret",
        f"order_test_123|{payment_id}".encode(),
        hashlib.sha256
    ).hexdigest()
    verified = client.post(
        "/api/payments/verify",
        json={
            "order_id": order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature
        },
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert verified.status_code == 200
    assert verified.json["order"]["payment_status"] == "PAID"

    wrong_signature = client.post(
        "/api/payments/verify",
        json={
            "order_id": order_id,
            "razorpay_payment_id": "pay_wrong",
            "razorpay_signature": "invalid"
        },
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert wrong_signature.status_code == 400

    monkeypatch.setattr(
        "razorpay.Client",
        lambda auth: SimpleNamespace(
            payment=SimpleNamespace(fetch=lambda _payment_id: {
                "order_id": "order_test_123",
                "amount": 250000,
                "status": "authorized"
            })
        )
    )
    authorized_only = client.post(
        "/api/payments/verify",
        json={
            "order_id": order_id,
            "razorpay_payment_id": "pay_authorized",
            "razorpay_signature": hmac.new(
                b"test-razorpay-secret",
                b"order_test_123|pay_authorized",
                hashlib.sha256
            ).hexdigest()
        },
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert authorized_only.status_code == 409

    confirmed = client.patch(
        f"/api/orders/{order_id}/status",
        json={"order_status": "CONFIRMED"},
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert confirmed.status_code == 200
    shipped_without_tracking = client.patch(
        f"/api/orders/{order_id}/status",
        json={"order_status": "SHIPPED"},
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert shipped_without_tracking.status_code == 400
    shipped = client.patch(
        f"/api/orders/{order_id}/status",
        json={"order_status": "SHIPPED", "tracking_number": "TRACK-1"},
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert shipped.status_code == 200
    delivered = client.patch(
        f"/api/orders/{order_id}/status",
        json={"order_status": "DELIVERED"},
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert delivered.status_code == 200

    review = client.post(
        f"/api/orders/{order_id}/reviews",
        json={"rating": 5, "comment": "Item matched the description"},
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert review.status_code == 201
    duplicate = client.post(
        f"/api/orders/{order_id}/reviews",
        json={"rating": 4},
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert duplicate.status_code == 409


def test_reports_admin_authorization_and_notifications(client, app):
    seller_token = register(client, "seller@example.test", "Seller")
    buyer_token = register(client, "buyer@example.test", "Buyer")
    admin_token = register(client, "admin@example.test", "Admin")
    product = create_listing(client, seller_token)

    with app.app_context():
        admin = User.query.filter_by(email="admin@example.test").first()
        admin.role = "ADMIN"
        db.session.commit()

    report = client.post(
        f"/api/products/{product['id']}/reports",
        json={"reason": "MISLEADING", "details": "Description seems inaccurate"},
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert report.status_code == 201
    assert client.get(
        "/api/admin/reports",
        headers={"Authorization": f"Bearer {buyer_token}"}
    ).status_code == 403

    reports = client.get(
        "/api/admin/reports",
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert reports.status_code == 200
    report_id = reports.json["reports"][0]["id"]
    resolved = client.patch(
        f"/api/admin/reports/{report_id}",
        json={"status": "RESOLVED"},
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert resolved.status_code == 200

    notifications = client.get(
        "/api/notifications",
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert notifications.status_code == 200


def test_order_cancellation_restores_listing_without_deleting_history(client):
    seller_token = register(client, "seller@example.test", "Seller")
    buyer_token = register(client, "buyer@example.test", "Buyer")
    wisher_token = register(client, "wisher@example.test", "Wisher")
    product = create_listing(client, seller_token)
    wishlist = client.post(
        f"/api/wishlist/{product['id']}",
        headers={"Authorization": f"Bearer {wisher_token}"}
    )
    assert wishlist.status_code == 200
    created = client.post(
        "/api/orders",
        json={"product_id": product["id"]},
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    order_id = created.json["order"]["id"]

    cancelled = client.post(
        f"/api/orders/{order_id}/cancel",
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert cancelled.status_code == 200
    assert cancelled.json["order"]["order_status"] == "CANCELLED"
    assert client.get("/api/products").json["products"][0]["status"] == "ACTIVE"
    assert client.get(
        "/api/orders",
        headers={"Authorization": f"Bearer {buyer_token}"}
    ).json["orders"][0]["id"] == order_id
    notifications = client.get(
        "/api/notifications",
        headers={"Authorization": f"Bearer {wisher_token}"}
    )
    assert [item["kind"] for item in notifications.json["notifications"]].count("availability") >= 2


def test_seller_can_update_listing_availability_without_deleting_it(client):
    seller_token = register(client, "seller@example.test", "Seller")
    buyer_token = register(client, "buyer@example.test", "Buyer")
    product = create_listing(client, seller_token)

    reserved = client.put(
        f"/api/products/{product['id']}",
        json={"status": "RESERVED"},
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert reserved.status_code == 200
    assert reserved.json["product"]["status"] == "RESERVED"

    buy = client.post(
        "/api/orders",
        json={"product_id": product["id"]},
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert buy.status_code == 409

    restored = client.put(
        f"/api/products/{product['id']}",
        json={"status": "ACTIVE"},
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert restored.status_code == 200
    assert client.get(f"/api/products/{product['id']}").status_code == 200


def test_owner_remove_hides_listing_and_can_restore_it(client, app):
    seller_token = register(client, "seller@example.test", "Seller")
    product = create_listing(client, seller_token)

    removed = client.delete(
        f"/api/products/{product['id']}",
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert removed.status_code == 200
    assert client.get(f"/api/products/{product['id']}").status_code == 404
    with app.app_context():
        stored = db.session.get(Product, product["id"])
        assert stored is not None
        assert stored.is_hidden is True

    restored = client.post(
        f"/api/products/{product['id']}/restore",
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert restored.status_code == 200
    assert client.get(f"/api/products/{product['id']}").status_code == 200


def test_admin_can_manage_users_and_moderate_products(client, app):
    admin_token = register(client, "admin@example.test", "Admin")
    seller_token = register(client, "seller@example.test", "Seller")
    with app.app_context():
        admin = User.query.filter_by(email="admin@example.test").first()
        admin.role = "ADMIN"
        seller_id = User.query.filter_by(email="seller@example.test").first().id
        db.session.commit()
    product = create_listing(client, seller_token)

    user_response = client.patch(
        f"/api/admin/users/{seller_id}",
        json={"is_active": False},
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert user_response.status_code == 200
    assert client.get(
        "/api/profile",
        headers={"Authorization": f"Bearer {seller_token}"}
    ).status_code == 401

    moderation = client.patch(
        f"/api/admin/products/{product['id']}",
        json={"is_hidden": True},
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert moderation.status_code == 200
    assert client.get(f"/api/products/{product['id']}").status_code == 404


def test_cors_allows_both_local_vite_hostnames():
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "JWT_SECRET_KEY": "test-signing-key-that-is-at-least-32-bytes",
        "CORS_ORIGINS": "http://localhost:5173"
    })
    response = app.test_client().options(
        "/api/products",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "GET"
        }
    )
    assert response.headers.get("Access-Control-Allow-Origin") == "http://127.0.0.1:5173"


def test_presence_and_real_time_message_notifications(client, app):
    seller_token = register(client, "seller@example.test", "Seller")
    buyer_token = register(client, "buyer@example.test", "Buyer")
    product = create_listing(client, seller_token)

    with app.app_context():
        seller = User.query.filter_by(email="seller@example.test").first()
        seller.last_seen = datetime.utcnow() - timedelta(seconds=120)
        seller_id = seller.id
        db.session.commit()

    stale = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert stale.json["user"]["is_online"] is False

    heartbeat = client.post(
        "/api/presence/heartbeat",
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert heartbeat.status_code == 200
    with app.app_context():
        assert db.session.get(User, seller_id).is_online

    seller_socket = socketio.test_client(app, auth={"token": seller_token})
    sent = client.post(
        f"/api/products/{product['id']}/messages",
        json={"message": "Is this still available?"},
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert sent.status_code == 201
    received_events = {event["name"] for event in seller_socket.get_received()}
    assert "new_message" in received_events
    assert "new_notification" in received_events
    seller_socket.disconnect()

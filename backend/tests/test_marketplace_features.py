from datetime import datetime, timedelta
from io import BytesIO
import hashlib
import hmac
import json

import pytest

from app import create_app
from extensions import db, socketio
from models import Category, Order, Product, User

TEST_JWT_SECRET = "test-signing-key-that-is-at-least-32-bytes"


@pytest.fixture
def marketplace(monkeypatch):
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "JWT_SECRET_KEY": TEST_JWT_SECRET,
        "CORS_ORIGINS": "*"
    })
    with app.app_context():
        db.create_all()
        db.session.add_all([
            Category(name=name) for name in (
                "Electronics", "Books", "Home & Furniture", "Other"
            )
        ])
        db.session.commit()
    monkeypatch.setenv("CLOUDINARY_CLOUD_NAME", "test-cloud")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "test-key")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "test-secret")
    yield app, app.test_client()
    with app.app_context():
        db.session.remove()
        db.drop_all()


def register(client, name, email, city):
    response = client.post("/api/auth/register", json={
        "name": name,
        "email": email,
        "password": "secure-password",
        "city": city
    })
    assert response.status_code == 201
    return response.json["access_token"], response.json["user"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def create_product(client, token, **overrides):
    data = {
        "title": "Used laptop",
        "description": "Good condition laptop",
        "category": "Electronics",
        "item_condition": "GOOD",
        "price": "12000",
        "city": "Product City"
    }
    data.update(overrides)
    response = client.post("/api/products", data=data, headers=auth(token))
    assert response.status_code == 201, response.json
    return response.json["product"]


def test_recently_viewed_preserves_order_without_counting_a_view(marketplace):
    _, client = marketplace
    seller_token, _ = register(client, "Seller", "seller@example.test", "Seller City")
    first = create_product(client, seller_token, title="First")
    second = create_product(client, seller_token, title="Second")

    response = client.get(
        f"/api/products/recently-viewed?ids={second['id']},{first['id']}"
    )
    assert [item["id"] for item in response.json["products"]] == [
        second["id"], first["id"]
    ]
    assert all("title" in item and "product" not in item for item in response.json["products"])
    assert all(item["view_count"] == 0 for item in response.json["products"])


def test_multiple_image_upload_and_seller_can_remove_a_saved_image(
    marketplace, monkeypatch
):
    _, client = marketplace
    token, _ = register(client, "Seller", "images@example.test", "Seller City")
    monkeypatch.setattr(
        "app.cloudinary.uploader.upload",
        lambda image, **_kwargs: {"secure_url": f"https://images.test/{image.filename}"}
    )
    data = {
        "title": "Camera",
        "description": "Camera with accessories",
        "category": "Electronics",
        "item_condition": "GOOD",
        "price": "5000",
        "city": "Product City",
        "images": [
            (BytesIO(b"\xff\xd8\xffjpeg-data"), "front.jpg"),
            (BytesIO(b"\x89PNG\r\n\x1a\npng-data"), "back.png")
        ]
    }
    created = client.post(
        "/api/products", data=data, headers=auth(token), content_type="multipart/form-data"
    )
    assert created.status_code == 201, created.json
    images = created.json["product"]["images"]
    assert [image["image_url"] for image in images] == [
        "https://images.test/front.jpg", "https://images.test/back.png"
    ]

    removed = client.put(
        f"/api/products/{created.json['product']['id']}",
        json={"remove_image_ids": [images[0]["id"]]},
        headers=auth(token)
    )
    assert removed.status_code == 200, removed.json
    assert [image["image_url"] for image in removed.json["product"]["images"]] == [
        "https://images.test/back.png"
    ]


def test_product_location_is_distinct_from_seller_profile_and_presence_updates(marketplace):
    app, client = marketplace
    seller_token, seller = register(client, "Seller", "location@example.test", "Seller City")
    product = create_product(client, seller_token, city="Listing City")

    response = client.get("/api/products")
    item = next(row for row in response.json["products"] if row["id"] == product["id"])
    assert item["city"] == "Listing City"
    assert item["seller"]["city"] == "Seller City"
    assert item["seller"]["is_online"] is True

    heartbeat = client.post("/api/presence/heartbeat", headers=auth(seller_token))
    assert heartbeat.status_code == 200
    with app.app_context():
        user = db.session.get(User, seller["id"])
        user.last_seen = datetime.utcnow() - timedelta(minutes=5)
        db.session.commit()
    offline = client.get("/api/products")
    item = next(row for row in offline.json["products"] if row["id"] == product["id"])
    assert item["seller"]["is_online"] is False


def test_advanced_attributes_and_availability_filters(marketplace):
    _, client = marketplace
    seller_token, _ = register(client, "Seller", "attributes@example.test", "City")
    product = create_product(
        client,
        seller_token,
        attributes='{"Brand":"Dell","RAM":"16GB"}'
    )
    matching = client.get("/api/products?q=16GB")
    assert [item["id"] for item in matching.json["products"]] == [product["id"]]

    reserved = client.patch(
        f"/api/products/{product['id']}/status",
        json={"status": "RESERVED"},
        headers=auth(seller_token)
    )
    assert reserved.json["product"]["status"] == "RESERVED"
    assert client.get("/api/products").json["products"] == []
    reopened = client.patch(
        f"/api/products/{product['id']}/status",
        json={"status": "ACTIVE"},
        headers=auth(seller_token)
    )
    assert reopened.status_code == 200
    sold = client.patch(
        f"/api/products/{product['id']}/status",
        json={"status": "SOLD"},
        headers=auth(seller_token)
    )
    assert sold.status_code == 200
    cannot_relist = client.patch(
        f"/api/products/{product['id']}/status",
        json={"status": "ACTIVE"},
        headers=auth(seller_token)
    )
    assert cannot_relist.status_code == 409


def test_live_message_is_persisted_and_emitted_to_authenticated_socket(marketplace):
    app, client = marketplace
    seller_token, seller = register(client, "Seller", "chat-seller@example.test", "City")
    buyer_token, buyer = register(client, "Buyer", "chat-buyer@example.test", "City")
    product = create_product(client, seller_token)

    seller_socket = socketio.test_client(app, auth={"token": seller_token})
    assert seller_socket.is_connected()
    buyer_socket = socketio.test_client(app, auth={"token": buyer_token})
    sent = buyer_socket.emit("send_message", {
        "token": buyer_token,
        "product_id": product["id"],
        "receiver_id": seller["id"],
        "message": "Is this still available?"
    }, callback=True)
    assert sent["success"] is True
    incoming = seller_socket.get_received()
    assert any(event["name"] == "new_message" for event in incoming)
    conversation = client.get(
        f"/api/messages/{product['id']}/{buyer['id']}",
        headers=auth(seller_token)
    )
    assert conversation.status_code == 200
    assert conversation.json["messages"][0]["message"] == "Is this still available?"
    seller_socket.disconnect()
    buyer_socket.disconnect()


def test_order_lifecycle_cancel_and_report_management(marketplace):
    app, client = marketplace
    seller_token, seller = register(client, "Seller", "order-seller@example.test", "City")
    buyer_token, _ = register(client, "Buyer", "order-buyer@example.test", "City")
    product = create_product(client, seller_token)
    wishlist = client.post(
        f"/api/wishlist/{product['id']}", headers=auth(buyer_token)
    )
    assert wishlist.status_code == 200

    order_response = client.post(
        "/api/orders", json={"product_id": product["id"]}, headers=auth(buyer_token)
    )
    assert order_response.status_code == 201
    order_id = order_response.json["order"]["id"]
    assert order_response.json["order"]["status"] == "PLACED"
    seller_notifications = client.get("/api/notifications", headers=auth(seller_token))
    assert any(item["kind"] == "wishlist" for item in seller_notifications.json["notifications"])
    assert any(item["kind"] == "order" for item in seller_notifications.json["notifications"])
    first_notification = seller_notifications.json["notifications"][0]
    assert client.patch(
        f"/api/notifications/{first_notification['id']}/read",
        headers=auth(seller_token)
    ).status_code == 200

    confirmed = client.patch(
        f"/api/orders/{order_id}", json={"action": "confirm"}, headers=auth(seller_token)
    )
    assert confirmed.json["order"]["status"] == "CONFIRMED"
    cancelled = client.patch(
        f"/api/orders/{order_id}", json={"action": "cancel"}, headers=auth(buyer_token)
    )
    assert cancelled.json["order"]["status"] == "CANCELLED"
    assert client.get("/api/products").json["products"][0]["status"] == "ACTIVE"

    product2 = create_product(client, seller_token, title="Reportable")
    report = client.post(
        f"/api/products/{product2['id']}/reports",
        json={"reason": "MISLEADING", "details": "Incorrect description"},
        headers=auth(buyer_token)
    )
    assert report.status_code == 201
    with app.app_context():
        admin = db.session.get(User, seller["id"])
        admin.role = "ADMIN"
        db.session.commit()
    admin_reports = client.get("/api/admin/reports", headers=auth(seller_token))
    assert admin_reports.status_code == 200
    assert admin_reports.json["reports"][0]["reason"] == "MISLEADING"
    resolved = client.patch(
        f"/api/admin/reports/{admin_reports.json['reports'][0]['id']}",
        json={"status": "RESOLVED"},
        headers=auth(seller_token)
    )
    assert resolved.json["report"]["status"] == "RESOLVED"


def test_payment_signature_is_rejected_before_provider_lookup(marketplace):
    _, client = marketplace
    seller_token, _ = register(client, "Seller", "payment-seller@example.test", "City")
    buyer_token, _ = register(client, "Buyer", "payment-buyer@example.test", "City")
    product = create_product(client, seller_token)
    order = client.post(
        "/api/orders", json={"product_id": product["id"]}, headers=auth(buyer_token)
    ).json["order"]
    with client.application.app_context():
        row = db.session.get(Order, order["id"])
        row.payment_reference = "order_test"
        db.session.commit()

    response = client.post("/api/payments/verify", json={
        "order_id": order["id"],
        "razorpay_order_id": "order_test",
        "razorpay_payment_id": "payment_test",
        "razorpay_signature": "not-a-valid-signature"
    }, headers=auth(buyer_token))
    assert response.status_code == 400
    assert "signature" in response.json["error"].lower()


def test_razorpay_webhook_requires_signature_and_reconciles_payment(marketplace, monkeypatch):
    app, client = marketplace
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "webhook-secret")
    seller_token, _ = register(client, "Seller", "webhook-seller@example.test", "City")
    buyer_token, _ = register(client, "Buyer", "webhook-buyer@example.test", "City")
    product = create_product(client, seller_token)
    order_response = client.post(
        "/api/orders", json={"product_id": product["id"]}, headers=auth(buyer_token)
    )
    order_id = order_response.json["order"]["id"]
    with app.app_context():
        order = db.session.get(Order, order_id)
        order.payment_reference = "order_webhook"
        db.session.commit()

    raw_body = json.dumps({
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": "pay_webhook",
                    "order_id": "order_webhook",
                    "amount": 1200000,
                    "currency": "INR",
                    "status": "captured"
                }
            }
        }
    }).encode()
    signature = hmac.new(
        b"webhook-secret", raw_body, hashlib.sha256
    ).hexdigest()

    rejected = client.post(
        "/api/payments/webhook", data=raw_body, content_type="application/json",
        headers={"X-Razorpay-Signature": "invalid"}
    )
    assert rejected.status_code == 401
    accepted = client.post(
        "/api/payments/webhook", data=raw_body, content_type="application/json",
        headers={"X-Razorpay-Signature": signature}
    )
    assert accepted.status_code == 200
    repeated = client.post(
        "/api/payments/webhook", data=raw_body, content_type="application/json",
        headers={"X-Razorpay-Signature": signature}
    )
    assert repeated.status_code == 200
    orders = client.get("/api/orders", headers=auth(buyer_token)).json["orders"]
    assert orders[0]["payment_status"] == "PAID"
    assert orders[0]["payment_id"] == "pay_webhook"


def test_verified_payment_tracking_review_and_seller_stats(marketplace, monkeypatch):
    app, client = marketplace
    seller_token, seller = register(client, "Seller", "full-seller@example.test", "City")
    buyer_token, _ = register(client, "Buyer", "full-buyer@example.test", "City")
    product = create_product(client, seller_token)
    order_response = client.post(
        "/api/orders", json={"product_id": product["id"]}, headers=auth(buyer_token)
    )
    order_id = order_response.json["order"]["id"]
    with app.app_context():
        order = db.session.get(Order, order_id)
        order.payment_reference = "order_test_approved"
        db.session.commit()

    import razorpay

    class PaymentResource:
        @staticmethod
        def fetch(_payment_id):
            return {
                "order_id": "order_test_approved",
                "status": "captured",
                "currency": "INR",
                "amount": 1200000
            }

    class RazorpayClient:
        def __init__(self, auth):
            self.payment = PaymentResource()

    monkeypatch.setattr(razorpay, "Client", RazorpayClient)
    payment_id = "pay_test_captured"
    signature = hmac.new(
        b"test-secret",
        f"order_test_approved|{payment_id}".encode(),
        hashlib.sha256
    ).hexdigest()
    verified = client.post("/api/payments/verify", json={
        "order_id": order_id,
        "razorpay_order_id": "order_test_approved",
        "razorpay_payment_id": payment_id,
        "razorpay_signature": signature
    }, headers=auth(buyer_token))
    assert verified.status_code == 200
    assert verified.json["order"]["payment_status"] == "PAID"
    assert verified.json["order"]["payment_id"] == payment_id

    shipped = client.patch(
        f"/api/orders/{order_id}",
        json={"action": "ship", "tracking_number": "TRACK-123"},
        headers=auth(seller_token)
    )
    assert shipped.json["order"]["tracking_number"] == "TRACK-123"
    delivered = client.patch(
        f"/api/orders/{order_id}", json={"action": "deliver"}, headers=auth(seller_token)
    )
    assert delivered.json["order"]["status"] == "DELIVERED"
    review = client.post(
        f"/api/orders/{order_id}/reviews",
        json={"rating": 5, "comment": "Great seller"},
        headers=auth(buyer_token)
    )
    assert review.status_code == 201
    seller_reviews = client.get(f"/api/sellers/{seller['id']}/reviews")
    assert seller_reviews.json["rating"] == 5
    dashboard = client.get("/api/seller/dashboard", headers=auth(seller_token))
    assert dashboard.json["stats"]["total_sales"] == 1
    assert dashboard.json["stats"]["total_views"] == 0


def test_admin_can_manage_categories_and_deactivate_users(marketplace):
    app, client = marketplace
    admin_token, admin = register(client, "Admin", "admin@example.test", "City")
    member_token, member = register(client, "Member", "member@example.test", "City")
    with app.app_context():
        account = db.session.get(User, admin["id"])
        account.role = "ADMIN"
        db.session.commit()

    created = client.post(
        "/api/categories", json={"name": "Garden"},
        headers=auth(admin_token)
    )
    assert created.status_code == 201
    updated = client.put(
        f"/api/categories/{created.json['category']['id']}",
        json={"name": "Garden & Outdoors"},
        headers=auth(admin_token)
    )
    assert updated.json["category"]["name"] == "Garden & Outdoors"

    disabled = client.patch(
        f"/api/admin/users/{member['id']}", json={"is_active": False},
        headers=auth(admin_token)
    )
    assert disabled.status_code == 200
    assert client.get("/api/profile", headers=auth(member_token)).status_code == 401


def test_upload_rejects_non_image_payload_even_with_image_extension(marketplace, monkeypatch):
    _, client = marketplace
    token, _ = register(client, "Seller", "upload-check@example.test", "City")
    called = []
    monkeypatch.setattr(
        "app.cloudinary.uploader.upload",
        lambda *_args, **_kwargs: called.append(True)
    )
    response = client.post(
        "/api/uploads/image",
        data={"image": (BytesIO(b"not an image"), "fake.jpg")},
        headers=auth(token),
        content_type="multipart/form-data"
    )
    assert response.status_code == 400
    assert not called

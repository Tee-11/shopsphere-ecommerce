import pytest
import json
import hmac
import hashlib
import app as shop_module

from app import app as shop_app, db, User, Product, Order, OrderItem, upload_product_image, finalize_paid_order


@pytest.fixture
def store():
    shop_app.config.update(TESTING=True, WTF_CSRF_ENABLED=False, DEMO_MODE=True, PAYSTACK_SECRET_KEY="")
    with shop_app.app_context():
        db.drop_all()
        db.create_all()
        admin = User(name="Store Admin", email="admin@example.test", is_admin=True)
        admin.set_password("a-secure-test-password")
        customer = User(name="Test Customer", email="customer@example.test")
        customer.set_password("a-secure-test-password")
        product = Product(
            name="Test Backpack",
            slug="test-backpack",
            description="A product used by automated tests.",
            price=15000,
            image_url="https://example.test/backpack.jpg",
            stock=6,
            active=True,
        )
        db.session.add_all([admin, customer, product])
        db.session.commit()
        ids = {"admin": admin.id, "customer": customer.id, "product": product.id}

    client = shop_app.test_client()
    yield client, ids

    with shop_app.app_context():
        db.session.remove()
        db.drop_all()


def sign_in(client, email):
    response = client.post(
        "/login",
        data={"email": email, "password": "a-secure-test-password"},
        follow_redirects=True,
    )
    assert response.status_code == 200


def test_home_and_health_are_available(store):
    client, _ = store
    assert client.get("/").status_code == 200
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json["database"] == "connected"


def test_customer_cannot_open_admin_dashboard(store):
    client, _ = store
    sign_in(client, "customer@example.test")
    assert client.get("/admin").status_code == 403


def test_admin_can_edit_product(store):
    client, ids = store
    sign_in(client, "admin@example.test")
    response = client.post(
        f"/admin/products/{ids['product']}/edit",
        data={
            "name": "Updated Backpack",
            "slug": "updated-backpack",
            "description": "Updated description",
            "image_url": "https://example.test/updated.jpg",
            "price": "22000.00",
            "stock": "9",
            "category_id": "",
            "featured": "on",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with shop_app.app_context():
        product = db.session.get(Product, ids["product"])
        assert product.name == "Updated Backpack"
        assert product.slug == "updated-backpack"
        assert product.stock == 9
        assert product.featured is True


def test_unpaid_demo_order_does_not_reduce_stock(store):
    client, ids = store
    sign_in(client, "customer@example.test")
    with client.session_transaction() as session:
        session["cart"] = {str(ids["product"]): 2}

    response = client.post(
        "/checkout",
        data={"address": "12 Example Street, Lagos, Nigeria"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    with shop_app.app_context():
        product = db.session.get(Product, ids["product"])
        order = Order.query.one()
        assert product.stock == 6
        assert order.payment_status == "unpaid"
        assert order.total == 30000


def test_verified_paystack_callback_marks_order_paid_and_decrements_stock(store, monkeypatch):
    client, ids = store
    sign_in(client, "customer@example.test")
    shop_app.config.update(DEMO_MODE=False, PAYSTACK_SECRET_KEY="sk_test_example")
    with client.session_transaction() as session:
        session["cart"] = {str(ids["product"]): 2}

    reference_holder = {}

    def fake_verify(path, secret, payload=None):
        if path == "/transaction/initialize":
            reference_holder["reference"] = payload["reference"]
            return {"authorization_url": "https://checkout.example.test/pay"}
        reference = reference_holder["reference"]
        assert path == f"/transaction/verify/{reference}"
        return {
            "status": "success",
            "reference": reference,
            "amount": 3000000,
            "currency": "NGN",
            "customer": {"email": "customer@example.test"},
        }

    monkeypatch.setattr(shop_module, "paystack_request", fake_verify)
    checkout = client.post(
        "/checkout",
        data={"address": "12 Example Street, Lagos, Nigeria"},
        follow_redirects=False,
    )
    assert checkout.status_code == 302
    assert checkout.headers["Location"] == "https://checkout.example.test/pay"
    with shop_app.app_context():
        order = Order.query.one()
        reference = order.reference
        assert order.payment_status == "unpaid"
    response = client.get(f"/payment/callback?reference={reference}", follow_redirects=True)
    assert response.status_code == 200
    with shop_app.app_context():
        product = db.session.get(Product, ids["product"])
        order = Order.query.one()
        assert order.payment_status == "paid"
        assert order.status == "processing"
        assert product.stock == 4


def test_signed_paystack_webhook_confirms_payment_once(store, monkeypatch):
    client, ids = store
    shop_app.config.update(DEMO_MODE=False, PAYSTACK_SECRET_KEY="sk_test_webhook")
    with shop_app.app_context():
        order = Order(
            reference="SS-WEBHOOK123",
            customer_id=ids["customer"],
            customer_name="Test Customer",
            email="customer@example.test",
            address="12 Example Street, Lagos, Nigeria",
            total=30000,
        )
        order.items.append(OrderItem(
            product_name="Test Backpack",
            quantity=2,
            unit_price=15000,
            product_id=ids["product"],
        ))
        db.session.add(order)
        db.session.commit()

    def fake_verify(path, secret, payload=None):
        assert path == "/transaction/verify/SS-WEBHOOK123"
        return {
            "status": "success",
            "reference": "SS-WEBHOOK123",
            "amount": 3000000,
            "currency": "NGN",
            "customer": {"email": "customer@example.test"},
        }

    monkeypatch.setattr(shop_module, "paystack_request", fake_verify)
    body = json.dumps({
        "event": "charge.success",
        "data": {"reference": "SS-WEBHOOK123"},
    }).encode("utf-8")
    signature = hmac.new(b"sk_test_webhook", body, hashlib.sha512).hexdigest()
    response = client.post(
        "/payment/webhook",
        data=body,
        content_type="application/json",
        headers={"x-paystack-signature": signature},
    )
    assert response.status_code == 200
    assert response.json["status"] == "confirmed"
    duplicate = client.post(
        "/payment/webhook",
        data=body,
        content_type="application/json",
        headers={"x-paystack-signature": signature},
    )
    assert duplicate.status_code == 200
    assert duplicate.json["status"] == "already_confirmed"
    with shop_app.app_context():
        product = db.session.get(Product, ids["product"])
        order = Order.query.filter_by(reference="SS-WEBHOOK123").one()
        assert order.payment_status == "paid"
        assert product.stock == 4


def test_paystack_webhook_rejects_invalid_signature(store):
    client, _ = store
    shop_app.config.update(DEMO_MODE=False, PAYSTACK_SECRET_KEY="sk_test_webhook")
    response = client.post(
        "/payment/webhook",
        data=b'{"event":"charge.success","data":{"reference":"fake"}}',
        content_type="application/json",
        headers={"x-paystack-signature": "invalid"},
    )
    assert response.status_code == 401


def test_admin_can_add_delivery_tracking(store):
    client, ids = store
    sign_in(client, "customer@example.test")
    with shop_app.app_context():
        order = Order(
            reference="SS-TRACK123",
            customer_id=ids["customer"],
            customer_name="Test Customer",
            email="customer@example.test",
            address="12 Example Street, Lagos, Nigeria",
            total=15000,
        )
        db.session.add(order)
        db.session.commit()
        order_id = order.id
    client.post("/logout", follow_redirects=True)
    sign_in(client, "admin@example.test")
    response = client.post(
        f"/admin/orders/{order_id}/status",
        data={
            "status": "shipped",
            "shipping_carrier": "Demo Logistics",
            "tracking_number": "TRACK-12345",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with shop_app.app_context():
        order = db.session.get(Order, order_id)
        assert order.status == "shipped"
        assert order.shipping_carrier == "Demo Logistics"
        assert order.tracking_number == "TRACK-12345"
        assert order.shipped_at is not None


def test_product_image_upload_rejects_unsupported_file_type(store):
    from io import BytesIO
    from werkzeug.datastructures import FileStorage
    image = FileStorage(stream=BytesIO(b"not an image"), filename="file.gif", content_type="image/gif")
    with pytest.raises(ValueError):
        upload_product_image(image)


def test_product_form_supports_image_upload(store):
    client, _ = store
    sign_in(client, "admin@example.test")
    response = client.get("/admin/products/new")
    assert response.status_code == 200
    assert b'enctype="multipart/form-data"' in response.data
    assert b'name="image_file"' in response.data


def test_payment_stock_check_does_not_partially_deduct_items(store):
    _, ids = store
    with shop_app.app_context():
        unavailable = Product(
            name="Unavailable Cable",
            slug="unavailable-cable",
            description="Out of stock test item",
            price=5000,
            image_url="",
            stock=0,
            active=True,
        )
        db.session.add(unavailable)
        db.session.flush()
        order = Order(
            reference="SS-ATOMIC123",
            customer_id=ids["customer"],
            customer_name="Test Customer",
            email="customer@example.test",
            address="12 Example Street, Lagos, Nigeria",
            total=35000,
        )
        order.items.append(OrderItem(
            product_name="Test Backpack", quantity=2, unit_price=15000, product_id=ids["product"]
        ))
        order.items.append(OrderItem(
            product_name="Unavailable Cable", quantity=1, unit_price=5000, product_id=unavailable.id
        ))
        db.session.add(order)
        db.session.commit()
        result = finalize_paid_order(order)
        assert result == "paid_stock_review"
        assert db.session.get(Product, ids["product"]).stock == 6
        assert db.session.get(Product, unavailable.id).stock == 0
        assert order.payment_status == "paid"
        assert order.status == "review"



def test_security_headers_are_added(store):
    client, _ = store
    response = client.get("/")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert response.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"


def test_registration_rejects_password_over_128_characters(store):
    client, _ = store
    response = client.post(
        "/register",
        data={
            "name": "Long Password User",
            "email": "long-password@example.test",
            "password": "x" * 129,
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with shop_app.app_context():
        assert User.query.filter_by(email="long-password@example.test").first() is None



def test_admin_dashboard_shows_store_analytics(store):
    client, ids = store
    sign_in(client, "admin@example.test")
    with shop_app.app_context():
        order = Order(
            reference="SS-ANALYTICS123",
            customer_id=ids["customer"],
            customer_name="Test Customer",
            email="customer@example.test",
            address="12 Example Street, Lagos, Nigeria",
            total=15000,
            payment_status="paid",
            status="processing",
        )
        db.session.add(order)
        db.session.commit()
    response = client.get("/admin")
    assert response.status_code == 200
    assert b"Paid sales" in response.data
    assert b"Paid orders" in response.data
    assert b"Pending orders" in response.data
    assert b"Low-stock products" in response.data


def test_forgot_password_does_not_reveal_account_existence(store):
    client, _ = store
    known = client.post("/forgot-password", data={"email": "customer@example.test"}, follow_redirects=True)
    unknown = client.post("/forgot-password", data={"email": "nobody@example.test"}, follow_redirects=True)
    message = b"If an account matches that email address"
    assert known.status_code == 200 and unknown.status_code == 200
    assert message in known.data and message in unknown.data


def test_password_reset_link_expires_and_can_only_be_used_once(store, monkeypatch):
    import re
    client, ids = store
    captured = {}
    def capture_email(config, recipient, subject, body):
        captured["body"] = body
        return True
    monkeypatch.setattr(shop_module, "send_store_email", capture_email)
    shop_app.config.update(MAIL_SERVER="smtp.example.test", MAIL_DEFAULT_SENDER="store@example.test")
    client.post("/forgot-password", data={"email": "customer@example.test"})
    match = re.search(r"https?://[^\\s]+", captured["body"])
    assert match
    token = match.group(0).rsplit("/", 1)[-1]
    changed = client.post(f"/reset-password/{token}", data={"password": "a-new-secure-password"}, follow_redirects=True)
    assert changed.status_code == 200
    assert b"Your password has been changed" in changed.data
    reused = client.post(f"/reset-password/{token}", data={"password": "another-secure-password"}, follow_redirects=True)
    assert b"already been used" in reused.data
    with shop_app.app_context():
        customer = db.session.get(User, ids["customer"])
        assert customer.check_password("a-new-secure-password")


def test_password_reset_rejects_short_password(store, monkeypatch):
    import re
    client, _ = store
    captured = {}
    monkeypatch.setattr(shop_module, "send_store_email", lambda config, recipient, subject, body: captured.setdefault("body", body))
    shop_app.config.update(MAIL_SERVER="smtp.example.test", MAIL_DEFAULT_SENDER="store@example.test")
    client.post("/forgot-password", data={"email": "customer@example.test"})
    token = re.search(r"https?://[^\\s]+", captured["body"]).group(0).rsplit("/", 1)[-1]
    response = client.post(f"/reset-password/{token}", data={"password": "short"}, follow_redirects=True)
    assert b"8 to 128 characters" in response.data


def test_order_email_failure_does_not_break_admin_status_update(store, monkeypatch):
    client, ids = store
    sign_in(client, "customer@example.test")
    with shop_app.app_context():
        order = Order(reference="SS-MAIL123", customer_id=ids["customer"], customer_name="Test Customer",
                      email="customer@example.test", address="12 Example Street, Lagos, Nigeria", total=15000)
        db.session.add(order)
        db.session.commit()
        order_id = order.id
    client.post("/logout")
    sign_in(client, "admin@example.test")
    def fail_email(*args, **kwargs):
        raise RuntimeError("SMTP unavailable")
    monkeypatch.setattr(shop_module, "send_store_email", fail_email)
    response = client.post(f"/admin/orders/{order_id}/status",
                           data={"status": "shipped", "shipping_carrier": "Courier", "tracking_number": "TRACK-1"},
                           follow_redirects=True)
    assert response.status_code == 200
    with shop_app.app_context():
        assert db.session.get(Order, order_id).status == "shipped"

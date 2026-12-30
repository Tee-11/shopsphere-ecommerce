import os
import json
import hmac
import hashlib
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from decimal import Decimal, InvalidOperation
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session, abort
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import or_, text, inspect
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from email_service import send_store_email

from config import Config

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, server_default=db.func.now())

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Category(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    slug = db.Column(db.String(90), unique=True, nullable=False)

class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(180), nullable=False)
    slug = db.Column(db.String(200), unique=True, nullable=False, index=True)
    description = db.Column(db.Text, nullable=False, default="")
    price = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    image_url = db.Column(db.String(500), nullable=False, default="")
    tryon_model_url = db.Column(db.String(1000), nullable=False, default="")
    tryon_model_type = db.Column(db.String(20), nullable=False, default="adult_male")
    stock = db.Column(db.Integer, nullable=False, default=0)
    category_id = db.Column(db.Integer, db.ForeignKey("category.id"))
    active = db.Column(db.Boolean, default=True, nullable=False)
    featured = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, server_default=db.func.now())
    category = db.relationship("Category", backref="products")

class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    reference = db.Column(db.String(40), unique=True, nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    customer_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), nullable=False)
    address = db.Column(db.Text, nullable=False)
    total = db.Column(db.Numeric(12, 2), nullable=False)
    status = db.Column(db.String(30), default="pending", nullable=False)
    payment_status = db.Column(db.String(30), default="unpaid", nullable=False)
    shipping_carrier = db.Column(db.String(100), nullable=True)
    tracking_number = db.Column(db.String(100), nullable=True)
    shipped_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, server_default=db.func.now())
    customer = db.relationship("User", backref="orders")
    items = db.relationship("OrderItem", backref="order", cascade="all, delete-orphan")

class OrderItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("order.id"), nullable=False)
    product_name = db.Column(db.String(180), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price = db.Column(db.Numeric(12, 2), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=True)

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def upload_product_image(file):
    if not file or not file.filename:
        return None
    if file.mimetype not in {"image/jpeg", "image/png", "image/webp"}:
        raise ValueError("Use a JPG, PNG or WebP image.")
    if not app.config.get("CLOUDINARY_URL"):
        raise RuntimeError("Image hosting is not configured yet. Add CLOUDINARY_URL in the hosting settings.")
    import cloudinary
    import cloudinary.uploader
    cloudinary.config(cloudinary_url=app.config["CLOUDINARY_URL"])
    result = cloudinary.uploader.upload(file, folder="shopsphere/products", resource_type="image", allowed_formats=["jpg", "jpeg", "png", "webp"], transformation=[{"width": 1600, "height": 1600, "crop": "limit"}])
    image_url = result.get("secure_url", "")
    if not image_url.startswith("https://"):
        raise RuntimeError("The image host did not return a secure image URL.")
    return image_url

def paystack_request(path, secret_key, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(
        "https://api.paystack.co" + path,
        data=data,
        headers={"Authorization": "Bearer " + secret_key, "Content-Type": "application/json"},
        method="POST" if payload is not None else "GET",
    )
    try:
        with urlopen(req, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        raise RuntimeError("Payment provider request failed.") from exc
    if not result.get("status"):
        raise RuntimeError("Payment provider rejected the request.")
    return result.get("data", {})


def finalize_paid_order(order):
    if order.payment_status == "paid":
        return "already_confirmed"
    locked_products = []
    for item in order.items:
        if not item.product_id:
            continue
        product = db.session.execute(
            db.select(Product).where(Product.id == item.product_id).with_for_update()
        ).scalar_one_or_none()
        if not product or product.stock < item.quantity:
            order.payment_status = "paid"
            order.status = "review"
            db.session.commit()
            return "paid_stock_review"
        locked_products.append((product, item.quantity))
    for product, quantity in locked_products:
        product.stock -= quantity
    order.payment_status = "paid"
    order.status = "processing"
    db.session.commit()
    return "confirmed"


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "login"
    login_manager.login_message_category = "info"
    login_manager.session_protection = "strong"
    csrf.init_app(app)

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if app.config.get("SESSION_COOKIE_SECURE"):
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.context_processor
    def shared_context():
        return {"store_name": app.config["STORE_NAME"], "currency": app.config["CURRENCY"], "demo_mode": app.config["DEMO_MODE"]}

    @app.template_filter("money")
    def money(value):
        try:
            return f"{Decimal(value):,.2f}"
        except (InvalidOperation, TypeError):
            return "0.00"

    @app.get("/")
    def home():
        featured = Product.query.filter_by(active=True).order_by(Product.featured.desc(), Product.created_at.desc()).limit(8).all()
        categories = Category.query.order_by(Category.name).all()
        return render_template("home.html", products=featured, categories=categories)

    @app.get("/shop")
    def shop():
        q = request.args.get("q", "").strip()
        category = request.args.get("category", "").strip()
        query = Product.query.filter_by(active=True)
        if q:
            query = query.filter(or_(Product.name.ilike(f"%{q}%"), Product.description.ilike(f"%{q}%")))
        if category:
            query = query.join(Category).filter(Category.slug == category)
        products = query.order_by(Product.featured.desc(), Product.created_at.desc()).all()
        return render_template("shop.html", products=products, categories=Category.query.order_by(Category.name).all(), q=q, selected_category=category)

    @app.get("/product/<slug>")
    def product_detail(slug):
        product = Product.query.filter_by(slug=slug, active=True).first_or_404()
        return render_template("product.html", product=product)

    @app.get("/product/<slug>/try-on")
    def product_try_on(slug):
        product = Product.query.filter_by(slug=slug, active=True).first_or_404()
        if not product.tryon_model_url:
            flash("A 3D try-on model is not available for this product yet.", "info")
            return redirect(url_for("product_detail", slug=product.slug))
        return render_template("try_on.html", product=product)

    @app.route("/cart", methods=["GET", "POST"])
    def cart():
        cart_data = session.get("cart", {})
        if request.method == "POST":
            product_id = str(request.form.get("product_id", ""))
            product = db.session.get(Product, int(product_id)) if product_id.isdigit() else None
            if not product or not product.active or product.stock < 1:
                flash("That product is currently unavailable.", "error")
            else:
                cart_data[product_id] = min(int(cart_data.get(product_id, 0)) + 1, product.stock)
                session["cart"] = cart_data
                flash("Added to your cart.", "success")
            return redirect(url_for("cart"))
        lines, total = [], Decimal("0.00")
        for product_id, quantity in cart_data.items():
            product = db.session.get(Product, int(product_id)) if str(product_id).isdigit() else None
            if product and product.active:
                qty = max(1, min(int(quantity), product.stock))
                subtotal = Decimal(product.price) * qty
                lines.append({"product": product, "quantity": qty, "subtotal": subtotal})
                total += subtotal
        return render_template("cart.html", lines=lines, total=total)

    @app.post("/cart/remove/<int:product_id>")
    def remove_from_cart(product_id):
        cart_data = session.get("cart", {})
        cart_data.pop(str(product_id), None)
        session["cart"] = cart_data
        return redirect(url_for("cart"))

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("home"))
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            if not name or len(name) > 120 or len(email) > 255 or "@" not in email or len(password) < 8 or len(password) > 128:
                flash("Enter a valid name and email. Passwords must contain 8 to 128 characters.", "error")
            elif User.query.filter_by(email=email).first():
                flash("An account with that email already exists.", "error")
            else:
                user = User(name=name, email=email)
                user.set_password(password)
                db.session.add(user)
                db.session.commit()
                login_user(user)
                flash("Your account has been created.", "success")
                return redirect(url_for("home"))
        return render_template("auth.html", mode="register")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("home"))
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user = User.query.filter_by(email=email).first() if len(email) <= 255 and len(password) <= 128 else None
            if user and user.check_password(password):
                login_user(user)
                return redirect(url_for("admin_dashboard" if user.is_admin else "home"))
            flash("Email or password is incorrect.", "error")
        return render_template("auth.html", mode="login")

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            user = User.query.filter_by(email=email).first() if len(email) <= 255 else None
            if user and app.config.get("MAIL_SERVER") and app.config.get("MAIL_DEFAULT_SENDER"):
                serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="shopsphere-password-reset")
                token = serializer.dumps({"user_id": user.id, "password_hash": user.password_hash})
                reset_url = url_for("reset_password", token=token, _external=True)
                try:
                    send_store_email(
                        app.config, user.email, f"Reset your {app.config['STORE_NAME']} password",
                        f"Hello {user.name},\n\nUse this link within one hour to reset your password:\n{reset_url}\n\nIf you did not request this, ignore this email."
                    )
                except Exception:
                    app.logger.exception("Password reset email could not be sent")
            flash("If an account matches that email address, password reset instructions will be sent.", "info")
            return redirect(url_for("login"))
        return render_template("forgot_password.html")

    @app.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password(token):
        serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="shopsphere-password-reset")
        try:
            data = serializer.loads(token, max_age=3600)
        except (BadSignature, SignatureExpired):
            flash("That password reset link is invalid or has expired. Request a new one.", "error")
            return redirect(url_for("forgot_password"))
        user = db.session.get(User, data.get("user_id"))
        if not user or data.get("password_hash") != user.password_hash:
            flash("That password reset link is invalid or has already been used.", "error")
            return redirect(url_for("forgot_password"))
        if request.method == "POST":
            password = request.form.get("password", "")
            if len(password) < 8 or len(password) > 128:
                flash("Your new password must contain 8 to 128 characters.", "error")
            else:
                user.set_password(password)
                db.session.commit()
                flash("Your password has been changed. You can now sign in.", "success")
                return redirect(url_for("login"))
        return render_template("reset_password.html")

    @app.post("/logout")
    @login_required
    def logout():
        logout_user()
        flash("You have been signed out.", "success")
        return redirect(url_for("home"))

    @app.route("/checkout", methods=["GET", "POST"])
    @login_required
    def checkout():
        cart_data = session.get("cart", {})
        lines, total = [], Decimal("0.00")
        for product_id, quantity in cart_data.items():
            product = db.session.get(Product, int(product_id)) if str(product_id).isdigit() else None
            if product and product.active and product.stock > 0:
                qty = max(1, min(int(quantity), product.stock))
                lines.append((product, qty))
                total += Decimal(product.price) * qty
        if not lines:
            flash("Your cart is empty.", "error")
            return redirect(url_for("cart"))
        if request.method == "POST":
            address = request.form.get("address", "").strip()
            if len(address) < 8:
                flash("Please enter a complete delivery address.", "error")
            else:
                import secrets
                order = Order(reference="SS-" + secrets.token_hex(16).upper(), customer_id=current_user.id,
                              customer_name=current_user.name, email=current_user.email, address=address, total=total)
                for product, qty in lines:
                    if product.stock < qty:
                        db.session.rollback()
                        flash("A product's stock has changed. Please review your cart.", "error")
                        return redirect(url_for("cart"))
                    order.items.append(OrderItem(product_name=product.name, quantity=qty,
                                                 unit_price=product.price, product_id=product.id))
                db.session.add(order)
                db.session.commit()
                if not app.config["DEMO_MODE"]:
                    secret_key = app.config["PAYSTACK_SECRET_KEY"]
                    if not secret_key:
                        db.session.delete(order)
                        db.session.commit()
                        flash("Online payment is not configured yet. Please contact the store owner.", "error")
                        return redirect(url_for("checkout"))
                    try:
                        payment = paystack_request("/transaction/initialize", secret_key, {
                            "email": current_user.email,
                            "amount": int((total * 100).quantize(Decimal("1"))),
                            "currency": app.config["CURRENCY"],
                            "reference": order.reference,
                            "callback_url": url_for("payment_callback", _external=True),
                            "metadata": {"order_reference": order.reference, "customer_id": current_user.id},
                        })
                    except RuntimeError:
                        db.session.delete(order)
                        db.session.commit()
                        flash("We could not start the payment. Please try again.", "error")
                        return redirect(url_for("checkout"))
                    session["cart"] = {}
                    return redirect(payment.get("authorization_url") or url_for("checkout"))
                session["cart"] = {}
                flash("Demo order created. No payment was collected.", "success")
                return redirect(url_for("my_orders"))
        return render_template("checkout.html", lines=lines, total=total)


    @app.get("/payment/callback")
    def payment_callback():
        reference = request.args.get("reference", "").strip()
        if not reference:
            flash("Payment reference is missing.", "error")
            return redirect(url_for("my_orders"))
        order = Order.query.filter_by(reference=reference).with_for_update().first()
        if not order:
            abort(404)
        if order.payment_status == "paid":
            flash("This order has already been paid.", "success")
            return redirect(url_for("my_orders"))
        secret_key = app.config["PAYSTACK_SECRET_KEY"]
        if not secret_key:
            flash("Payment verification is unavailable. Contact the store owner.", "error")
            return redirect(url_for("my_orders"))
        try:
            payment = paystack_request("/transaction/verify/" + reference, secret_key)
        except RuntimeError:
            flash("We could not verify your payment yet. Check your orders again shortly.", "error")
            return redirect(url_for("my_orders"))
        expected_amount = int((Decimal(order.total) * 100).quantize(Decimal("1")))
        if (payment.get("status") != "success"
                or payment.get("reference") != order.reference
                or int(payment.get("amount", -1)) != expected_amount
                or payment.get("currency") != app.config["CURRENCY"]
                or (payment.get("customer") or {}).get("email", "").lower() != order.email.lower()):
            order.payment_status = "failed"
            db.session.commit()
            flash("Payment could not be confirmed. Contact the store owner if money was deducted.", "error")
            return redirect(url_for("my_orders"))
        try:
            result = finalize_paid_order(order)
        except Exception:
            db.session.rollback()
            flash("Payment was received but order confirmation needs support review.", "error")
            return redirect(url_for("my_orders"))
        if result == "paid_stock_review":
            flash("Payment received, but stock needs manual review. Contact the store owner.", "error")
            return redirect(url_for("my_orders"))
        try:
            send_store_email(
                app.config, order.email, f"Payment confirmed — {app.config['STORE_NAME']}",
                f"Hello {order.customer_name},\n\nYour payment for order {order.reference} has been confirmed. The order is now processing."
            )
        except Exception:
            app.logger.exception("Payment confirmation email could not be sent")
        flash("Payment confirmed. Your order is now processing.", "success")
        return redirect(url_for("my_orders"))


    @app.post("/payment/webhook")
    @csrf.exempt
    def payment_webhook():
        secret_key = app.config["PAYSTACK_SECRET_KEY"]
        signature = request.headers.get("x-paystack-signature", "")
        raw_body = request.get_data()
        if not secret_key or not signature:
            abort(401)
        expected_signature = hmac.new(
            secret_key.encode("utf-8"), raw_body, hashlib.sha512
        ).hexdigest()
        if not hmac.compare_digest(signature, expected_signature):
            abort(401)
        try:
            event = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            abort(400)
        if event.get("event") != "charge.success":
            return {"status": "ignored"}
        reference = (event.get("data") or {}).get("reference", "")
        if not reference:
            abort(400)
        try:
            payment = paystack_request("/transaction/verify/" + reference, secret_key)
        except RuntimeError:
            return {"status": "verification_pending"}, 503
        order = Order.query.filter_by(reference=reference).with_for_update().first()
        if not order:
            return {"status": "unknown_order"}, 404
        if order.payment_status == "paid":
            return {"status": "already_confirmed"}
        expected_amount = int((Decimal(order.total) * 100).quantize(Decimal("1")))
        if (payment.get("status") != "success"
                or payment.get("reference") != order.reference
                or int(payment.get("amount", -1)) != expected_amount
                or payment.get("currency") != app.config["CURRENCY"]
                or (payment.get("customer") or {}).get("email", "").lower() != order.email.lower()):
            order.payment_status = "failed"
            db.session.commit()
            return {"status": "payment_mismatch"}, 400
        result = finalize_paid_order(order)
        if result == "confirmed":
            try:
                send_store_email(
                    app.config, order.email, f"Payment confirmed — {app.config['STORE_NAME']}",
                    f"Hello {order.customer_name},\n\nYour payment for order {order.reference} has been confirmed. The order is now processing."
                )
            except Exception:
                app.logger.exception("Webhook payment email could not be sent")
        return {"status": result}

    @app.get("/account/orders")
    @login_required
    def my_orders():
        orders = Order.query.filter_by(customer_id=current_user.id).order_by(Order.created_at.desc()).all()
        return render_template("orders.html", orders=orders, admin=False)

    @app.get("/admin")
    @admin_required
    def admin_dashboard():
        paid_revenue = db.session.query(db.func.coalesce(db.func.sum(Order.total), 0)).filter_by(payment_status="paid").scalar()
        paid_orders_count = Order.query.filter_by(payment_status="paid").count()
        pending_orders_count = Order.query.filter_by(status="pending").count()
        low_stock_count = Product.query.filter(Product.active.is_(True), Product.stock <= 5).count()
        return render_template("admin.html", products=Product.query.order_by(Product.created_at.desc()).all(),
                               orders=Order.query.order_by(Order.created_at.desc()).limit(30).all(),
                               users_count=User.query.count(), products_count=Product.query.count(),
                               orders_count=Order.query.count(), paid_revenue=paid_revenue,
                               paid_orders_count=paid_orders_count, pending_orders_count=pending_orders_count,
                               low_stock_count=low_stock_count)


    @app.route("/admin/categories/new", methods=["GET", "POST"])
    @admin_required
    def admin_category_new():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            slug = request.form.get("slug", "").strip().lower()
            if (not name or len(name) > 80 or not slug or len(slug) > 90
                    or any(ch not in "abcdefghijklmnopqrstuvwxyz0123456789-" for ch in slug)):
                flash("Enter a category name and a lowercase URL slug using letters, numbers and hyphens.", "error")
            elif Category.query.filter(or_(Category.name.ilike(name), Category.slug == slug)).first():
                flash("A category with that name or slug already exists.", "error")
            else:
                db.session.add(Category(name=name, slug=slug))
                db.session.commit()
                flash("Category created.", "success")
                return redirect(url_for("admin_dashboard"))
        return render_template("category_form.html")

    @app.route("/admin/products/new", methods=["GET", "POST"])
    @admin_required
    def admin_product_new():
        categories = Category.query.order_by(Category.name).all()
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            slug = request.form.get("slug", "").strip().lower()
            description = request.form.get("description", "").strip()
            image_url = request.form.get("image_url", "").strip()
            tryon_model_url = request.form.get("tryon_model_url", "").strip()
            tryon_model_type = request.form.get("tryon_model_type", "adult_male").strip()
            try:
                uploaded_image = upload_product_image(request.files.get("image_file"))
                if uploaded_image:
                    image_url = uploaded_image
            except Exception as exc:
                flash(str(exc) if isinstance(exc, (ValueError, RuntimeError)) else "Image upload failed. Please try again.", "error")
                return render_template("product_form.html", categories=categories)
            category_value = request.form.get("category_id", "").strip()
            try:
                price = Decimal(request.form.get("price", ""))
                stock = int(request.form.get("stock", ""))
                category_id = int(category_value) if category_value else None
            except (InvalidOperation, ValueError):
                flash("Enter a valid price, stock quantity and category.", "error")
                return render_template("product_form.html", categories=categories)
            from urllib.parse import urlparse
            image_scheme = urlparse(image_url).scheme if image_url else ""
            model_scheme = urlparse(tryon_model_url).scheme if tryon_model_url else ""
            valid_model_type = tryon_model_type in {"adult_male", "adult_female", "baby"}
            valid_model_url = not tryon_model_url or (model_scheme == "https" and len(tryon_model_url) <= 1000 and urlparse(tryon_model_url).path.lower().endswith((".glb", ".gltf")))
            valid_category = category_id is None or db.session.get(Category, category_id) is not None
            valid_slug = bool(slug) and len(slug) <= 200 and all(ch in "abcdefghijklmnopqrstuvwxyz0123456789-" for ch in slug)
            if (not name or len(name) > 180 or not valid_slug or price < 0 or not price.is_finite()
                    or stock < 0 or not valid_category or Product.query.filter_by(slug=slug).first()
                    or (image_url and image_scheme not in {"http", "https"}) or not valid_model_url or not valid_model_type):
                flash("Check the product details, unique lowercase slug, price, stock, category and image URL.", "error")
            else:
                product = Product(name=name, slug=slug, description=description, image_url=image_url,
                                  price=price, stock=stock, category_id=category_id,
                                  tryon_model_url=tryon_model_url, tryon_model_type=tryon_model_type,
                                  featured=bool(request.form.get("featured")))
                db.session.add(product)
                db.session.commit()
                flash("Product added.", "success")
                return redirect(url_for("admin_dashboard"))
        return render_template("product_form.html", categories=categories)


    @app.route("/admin/products/<int:product_id>/edit", methods=["GET", "POST"])
    @admin_required
    def admin_product_edit(product_id):
        product = db.session.get(Product, product_id) or abort(404)
        categories = Category.query.order_by(Category.name).all()
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            slug = request.form.get("slug", "").strip().lower()
            description = request.form.get("description", "").strip()
            image_url = request.form.get("image_url", "").strip()
            tryon_model_url = request.form.get("tryon_model_url", "").strip()
            tryon_model_type = request.form.get("tryon_model_type", "adult_male").strip()
            try:
                uploaded_image = upload_product_image(request.files.get("image_file"))
                if uploaded_image:
                    image_url = uploaded_image
            except Exception as exc:
                flash(str(exc) if isinstance(exc, (ValueError, RuntimeError)) else "Image upload failed. Please try again.", "error")
                return render_template("product_form.html", categories=categories, product=product)
            category_value = request.form.get("category_id", "").strip()
            try:
                price = Decimal(request.form.get("price", ""))
                stock = int(request.form.get("stock", ""))
                category_id = int(category_value) if category_value else None
            except (InvalidOperation, ValueError):
                flash("Enter a valid price, stock quantity and category.", "error")
                return render_template("product_form.html", categories=categories, product=product)
            from urllib.parse import urlparse
            image_scheme = urlparse(image_url).scheme if image_url else ""
            model_scheme = urlparse(tryon_model_url).scheme if tryon_model_url else ""
            valid_model_type = tryon_model_type in {"adult_male", "adult_female", "baby"}
            valid_model_url = not tryon_model_url or (model_scheme == "https" and len(tryon_model_url) <= 1000 and urlparse(tryon_model_url).path.lower().endswith((".glb", ".gltf")))
            duplicate_slug = Product.query.filter(Product.slug == slug, Product.id != product.id).first()
            valid_category = category_id is None or db.session.get(Category, category_id) is not None
            if (not name or len(name) > 180 or not slug or len(slug) > 200
                    or any(ch not in "abcdefghijklmnopqrstuvwxyz0123456789-" for ch in slug)
                    or price < 0 or stock < 0 or duplicate_slug or not valid_category
                    or (image_url and image_scheme not in {"http", "https"}) or not valid_model_url or not valid_model_type):
                flash("Check the product details. Use a unique lowercase URL slug, valid price, stock and image URL.", "error")
            else:
                product.name = name
                product.slug = slug
                product.description = description
                product.image_url = image_url
                product.tryon_model_url = tryon_model_url
                product.tryon_model_type = tryon_model_type
                product.price = price
                product.stock = stock
                product.category_id = category_id
                product.featured = "featured" in request.form
                db.session.commit()
                flash("Product updated.", "success")
                return redirect(url_for("admin_dashboard"))
        return render_template("product_form.html", categories=categories, product=product)

    @app.post("/admin/products/<int:product_id>/toggle")
    @admin_required
    def admin_product_toggle(product_id):
        product = db.session.get(Product, product_id) or abort(404)
        product.active = not product.active
        db.session.commit()
        flash("Product visibility updated.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.post("/admin/orders/<int:order_id>/status")
    @admin_required
    def admin_order_status(order_id):
        order = db.session.get(Order, order_id) or abort(404)
        status = request.form.get("status", "")
        allowed_statuses = {"pending", "processing", "shipped", "completed", "cancelled", "review"}
        if status in allowed_statuses:
            if status in {"processing", "shipped", "completed"} and order.payment_status != "paid" and not app.config["DEMO_MODE"]:
                flash("This order cannot be fulfilled until payment is verified.", "error")
            else:
                carrier = request.form.get("shipping_carrier", "").strip()
                tracking = request.form.get("tracking_number", "").strip()
                if len(carrier) > 100 or len(tracking) > 100:
                    flash("Shipping carrier and tracking number must be 100 characters or fewer.", "error")
                else:
                    from datetime import datetime, timezone
                    order.status = status
                    order.shipping_carrier = carrier or None
                    order.tracking_number = tracking or None
                    if status == "shipped" and not order.shipped_at:
                        order.shipped_at = datetime.now(timezone.utc)
                    db.session.commit()
                    try:
                        email_body = (
                            f"Hello {order.customer_name},\n\nYour order {order.reference} is now marked as: {status}.\n"
                            + (f"Carrier: {order.shipping_carrier}\n" if order.shipping_carrier else "")
                            + (f"Tracking number: {order.tracking_number}\n" if order.tracking_number else "")
                        )
                        send_store_email(app.config, order.email, f"Order update — {app.config['STORE_NAME']}", email_body)
                    except Exception:
                        app.logger.exception("Order status email could not be sent")
                    flash("Order and delivery details updated.", "success")
        return redirect(url_for("admin_dashboard"))


    @app.route("/setup-admin", methods=["GET", "POST"])
    def setup_admin():
        # One-time bootstrap: unavailable after the first administrator exists.
        if User.query.filter_by(is_admin=True).first() or not app.config["SETUP_TOKEN"]:
            abort(404)
        if request.method == "POST":
            supplied_token = request.form.get("setup_token", "")
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            import hmac
            if not hmac.compare_digest(supplied_token, app.config["SETUP_TOKEN"]):
                flash("Setup token is incorrect.", "error")
            elif not name or "@" not in email or len(password) < 12:
                flash("Enter a valid name and email. Admin passwords must contain at least 12 characters.", "error")
            elif User.query.filter_by(email=email).first():
                flash("An account with that email already exists.", "error")
            else:
                admin = User(name=name, email=email, is_admin=True)
                admin.set_password(password)
                db.session.add(admin)
                db.session.commit()
                login_user(admin)
                flash("Your store administrator account is ready. The setup page is now disabled.", "success")
                return redirect(url_for("admin_dashboard"))
        return render_template("setup_admin.html")

    @app.get("/health")
    def health():
        try:
            db.session.execute(text("SELECT 1"))
            return {"status": "ok", "database": "connected", "mode": "demo" if app.config["DEMO_MODE"] else "production"}
        except Exception:
            db.session.rollback()
            return {"status": "degraded", "database": "unavailable"}, 503

    @app.cli.command("init-db")
    def init_db_command():
        db.create_all()
        print("Database tables created.")

    @app.cli.command("seed-demo")
    def seed_demo_command():
        db.create_all()
        if Product.query.first():
            print("Products already exist; skipping demo seed.")
            return
        names = [
            ("Everyday Backpack", "everyday-backpack", "A versatile everyday backpack with organised storage.", "Accessories", 18500, 18, "https://images.unsplash.com/photo-1553062407-98eeb64c6a62?w=900"),
            ("Minimal Wristwatch", "minimal-wristwatch", "A clean, modern watch for everyday wear.", "Accessories", 32500, 12, "https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=900"),
            ("Wireless Headphones", "wireless-headphones", "Comfortable wireless headphones for work and travel.", "Electronics", 48900, 9, "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=900"),
            ("Classic Trainers", "classic-trainers", "Comfortable trainers with a timeless silhouette.", "Fashion", 42000, 15, "https://images.unsplash.com/photo-1542291026-7eec264c27ff?w=900"),
            ("Ceramic Table Lamp", "ceramic-table-lamp", "A warm, understated lamp for modern interiors.", "Home", 27500, 7, "https://images.unsplash.com/photo-1507473885765-e6ed057f782c?w=900"),
            ("Everyday Sunglasses", "everyday-sunglasses", "Lightweight sunglasses with a classic frame.", "Fashion", 16000, 20, "https://images.unsplash.com/photo-1511499767150-a48a237f0083?w=900"),
        ]
        for name, slug, description, category_name, price, stock, image in names:
            category = Category.query.filter_by(name=category_name).first()
            if not category:
                category = Category(name=category_name, slug=category_name.lower())
                db.session.add(category)
                db.session.flush()
            db.session.add(Product(name=name, slug=slug, description=description, category=category,
                                   price=price, stock=stock, image_url=image, featured=True))
        db.session.commit()
        print("Demo products added.")

    @app.cli.command("create-admin")
    def create_admin_command():
        import getpass
        email = input("Admin email: ").strip().lower()
        name = input("Admin name: ").strip()
        password = getpass.getpass("Admin password (minimum 12 characters): ")
        if len(password) < 12 or User.query.filter_by(email=email).first():
            print("Password too short or email already registered.")
            return
        user = User(name=name, email=email, is_admin=True)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        print("Admin account created.")

    with app.app_context():
        db.create_all()
        inspector = inspect(db.engine)
        if "product" in inspector.get_table_names():
            product_columns = {column["name"] for column in inspector.get_columns("product")}
            additions = [("tryon_model_url", "VARCHAR(1000) NOT NULL DEFAULT ''"), ("tryon_model_type", "VARCHAR(20) NOT NULL DEFAULT 'adult_male'")]
            for column_name, column_type in additions:
                if column_name not in product_columns:
                    db.session.execute(text("ALTER TABLE product ADD COLUMN " + column_name + " " + column_type))
                    db.session.commit()
        if "order_item" in inspector.get_table_names():
            existing_columns = {column["name"] for column in inspector.get_columns("order_item")}
            if "product_id" not in existing_columns:
                db.session.execute(text("ALTER TABLE order_item ADD COLUMN product_id INTEGER REFERENCES product(id)"))
                db.session.commit()
        if "order" in inspector.get_table_names():
            order_columns = {column["name"] for column in inspector.get_columns("order")}
            for column_name, column_type in [
                ("shipping_carrier", "VARCHAR(100)"),
                ("tracking_number", "VARCHAR(100)"),
                ("shipped_at", "TIMESTAMP"),
            ]:
                if column_name not in order_columns:
                    statement = "ALTER TABLE \"order\" ADD COLUMN " + column_name + " " + column_type
                    db.session.execute(text(statement))
                    db.session.commit()

    with app.app_context():
        if app.config["DEMO_MODE"] and not Product.query.first():
            demo_items = [
                ("Everyday Backpack", "everyday-backpack", "A versatile everyday backpack with organised storage.", "Accessories", 18500, 18, "https://images.unsplash.com/photo-1553062407-98eeb64c6a62?w=900"),
                ("Minimal Wristwatch", "minimal-wristwatch", "A clean, modern watch for everyday wear.", "Accessories", 32500, 12, "https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=900"),
                ("Wireless Headphones", "wireless-headphones", "Comfortable wireless headphones for work and travel.", "Electronics", 48900, 9, "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=900"),
                ("Classic Trainers", "classic-trainers", "Comfortable trainers with a timeless silhouette.", "Fashion", 42000, 15, "https://images.unsplash.com/photo-1542291026-7eec264c27ff?w=900"),
                ("Ceramic Table Lamp", "ceramic-table-lamp", "A warm, understated lamp for modern interiors.", "Home", 27500, 7, "https://images.unsplash.com/photo-1507473885765-e6ed057f782c?w=900"),
                ("Everyday Sunglasses", "everyday-sunglasses", "Lightweight sunglasses with a classic frame.", "Fashion", 16000, 20, "https://images.unsplash.com/photo-1511499767150-a48a237f0083?w=900"),
            ]
            for name, slug, description, category_name, price, stock, image in demo_items:
                category = Category.query.filter_by(name=category_name).first()
                if not category:
                    category = Category(name=category_name, slug=category_name.lower())
                    db.session.add(category)
                    db.session.flush()
                db.session.add(Product(name=name, slug=slug, description=description, category=category,
                                       price=price, stock=stock, image_url=image, featured=True))
            db.session.commit()
    
    
    return app

app = create_app()

if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")

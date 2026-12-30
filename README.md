# ShopSphere

A configurable Flask e-commerce starter platform intended for demonstration and independent buyer deployment.

## Current project status

This is the first working foundation, not yet a finished commercial release. The storefront, product catalogue, customer accounts, session cart, order creation, admin product creation/editing, product visibility controls, order status management with carrier/tracking details, health check and database setup are included. Paystack checkout initialization and server-side callback verification are implemented for a configured merchant account. A shipping carrier integration, discounts/tax rules, returns/refunds, formal versioned database migrations, persistent rate limiting, broader hosted end-to-end coverage and a full production security review remain before a commercial launch. Password recovery and order email notifications are available when SMTP is configured. The current CI suite has 18 passing tests; this does not replace hosted end-to-end payment and deployment testing. Product image uploads are supported through optional Cloudinary configuration; without it, admins can continue using secure image URLs.

## Technology

- Python / Flask
- Flask-SQLAlchemy and PostgreSQL
- Flask-Login
- Flask-WTF CSRF protection
- Render deployment configuration
- Neon PostgreSQL compatible through DATABASE_URL

## Local setup

1. Install Python 3.12 or newer.
2. Create and activate a virtual environment.
3. Install dependencies: `pip install -r requirements.txt`
4. Copy `.env.example` to `.env` and set a strong SECRET_KEY and DATABASE_URL. SQLite is used automatically if DATABASE_URL is omitted for local experimentation.
5. Initialise tables: `flask --app app init-db`
6. Add sample products: `flask --app app seed-demo`
7. Create an administrator: `flask --app app create-admin`
8. Run: `flask --app app run`

## Automated tests

Run the test suite locally with `pytest -q`. GitHub Actions also runs the tests automatically for pushes and pull requests to `main`.

## Render + Neon

Create a Neon project and database, then copy its pooled or direct PostgreSQL connection string into Render as DATABASE_URL. Ensure the URL starts with `postgresql://` and includes SSL settings required by Neon. Set a unique SECRET_KEY, DEMO_MODE=true for the public demo, STORE_NAME, CURRENCY, and a long random SETUP_TOKEN. For persistent product image uploads, create a Cloudinary account and add its private `CLOUDINARY_URL` to Render environment settings. Do not put this value in GitHub or chat. For password reset and order emails, add MAIL_SERVER, MAIL_PORT, MAIL_USERNAME, MAIL_PASSWORD, MAIL_USE_TLS and MAIL_DEFAULT_SENDER as private Render environment variables. Without SMTP, password reset messages cannot be delivered. For payment testing on a separate non-demo deployment, set DEMO_MODE=false and add PAYSTACK_SECRET_KEY using a Paystack test secret key in Render's private environment settings. Set the Paystack callback URL to `https://YOUR-RENDER-SERVICE.onrender.com/payment/callback` and the webhook URL to `https://YOUR-RENDER-SERVICE.onrender.com/payment/webhook` in the Paystack dashboard. The webhook signature is checked and the transaction is independently verified server-side; duplicate successful webhook events are handled safely. Product stock is checked for all order items before any stock is deducted; orders with a stock conflict are flagged for manual review. Deploy using the included render.yaml. For the first admin, open /setup-admin and enter the SETUP_TOKEN plus the admin details. This page disables itself after the first admin is created. Keep the token private and remove or rotate it after setup.

## Demo and production modes

- Demo mode should use sample data and test payment credentials only.
- Production mode must use the buyer's own hosting, database, domain, payment merchant account and private keys.
- Set DEMO_MODE=false only after production configuration and security checks are complete.
- Never commit .env files, database credentials, payment keys, or real customer data.

## Important payment note

When DEMO_MODE=true, checkout creates unpaid demo orders and does not collect money or reduce stock. When DEMO_MODE=false, a configured PAYSTACK_SECRET_KEY is required: checkout initializes a Paystack transaction and the callback verifies the transaction server-side against its reference, amount, currency and customer email before marking the order paid and reducing stock. Use Paystack test keys for testing first. Live payments require the store owner's approved merchant account and live keys. Do not put secret keys in source control.

## Admin access

For a hosted installation, create the first administrator at `/setup-admin` using the private `SETUP_TOKEN` environment variable. The page becomes unavailable once an administrator exists. Locally, the CLI command `flask --app app create-admin` is also available. Do not expose ordinary admin registration publicly.

## Licence and resale

No licence has been selected yet. Before resale, confirm ownership and licences for all dependencies, fonts, images and other assets, then add an appropriate licence and sale agreement.


## 3D virtual try-on

Products can optionally include a public HTTPS GLB/GLTF clothing model URL and mannequin type (adult male, adult female or baby). Customers can open the 3D fitting room from a product page, rotate and zoom the mannequin, and preview garment material colours. The garment model must be authored and aligned to the mannequin origin and scale; this viewer does not automatically tailor arbitrary 3D clothing or infer customer body measurements. Host model files on a service that permits cross-origin access. Existing products remain compatible and do not show the try-on link until a model URL is added.

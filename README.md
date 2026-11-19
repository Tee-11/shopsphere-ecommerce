# ShopSphere

A configurable Flask e-commerce starter platform intended for demonstration and independent buyer deployment.

## Current project status

This is the first working foundation, not yet a finished commercial release. The storefront, product catalogue, customer accounts, session cart, order creation, admin product creation/editing, product visibility controls, order status management, health check and database setup are included. Payment collection, shipping integrations, image uploads, advanced inventory controls, automated tests and production hardening remain to be completed and verified.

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

Create a Neon project and database, then copy its pooled or direct PostgreSQL connection string into Render as DATABASE_URL. Ensure the URL starts with `postgresql://` and includes SSL settings required by Neon. Set a unique SECRET_KEY, DEMO_MODE=true for the public demo, STORE_NAME, CURRENCY, and a long random SETUP_TOKEN. Deploy using the included render.yaml. For the first admin, open /setup-admin and enter the SETUP_TOKEN plus the admin details. This page disables itself after the first admin is created. Keep the token private and remove or rotate it after setup.

## Demo and production modes

- Demo mode should use sample data and test payment credentials only.
- Production mode must use the buyer's own hosting, database, domain, payment merchant account and private keys.
- Set DEMO_MODE=false only after production configuration and security checks are complete.
- Never commit .env files, database credentials, payment keys, or real customer data.

## Important payment note

Checkout currently creates an unpaid demo order only. It does not collect money or reduce stock. Stock must be deducted only after a payment is securely verified in a future payment integration. Paystack and other payment gateways must be integrated and verified server-side before this software is used for live transactions.

## Admin access

For a hosted installation, create the first administrator at `/setup-admin` using the private `SETUP_TOKEN` environment variable. The page becomes unavailable once an administrator exists. Locally, the CLI command `flask --app app create-admin` is also available. Do not expose ordinary admin registration publicly.

## Licence and resale

No licence has been selected yet. Before resale, confirm ownership and licences for all dependencies, fonts, images and other assets, then add an appropriate licence and sale agreement.

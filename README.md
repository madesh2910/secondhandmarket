# SecondHandMarketplace

A peer-to-peer marketplace MVP for buying and selling pre-owned products.

## Stack
- React + Vite + Axios + React Router
- Python Flask REST API + SQLAlchemy + Flask-Migrate
- MySQL Community Edition
- JWT authentication
- Flask-SocketIO chat foundation
- Cloudinary image uploads
- Razorpay test-mode payment order creation
- Pytest and Postman collection

## 1. Create or upgrade the database
For a fresh install, create a schema named `secondhand_marketplace` in MySQL Workbench, then run `database/schema.sql` while that schema is selected. The SQL file intentionally contains no `CREATE DATABASE` or `DROP DATABASE` statements.

For an existing installation, make a database backup, then run `python migrate_features.py` from `backend/`. This migration only adds missing columns and tables; it does not update, delete, or overwrite existing rows. New columns receive schema defaults. It is not run automatically when the API starts.

Optional sample category data is in `database/seed.sql`.

## 2. Backend setup
```bash
cd backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate
pip install -r requirements.txt
```
Copy `.env.example` to `backend/.env` (or copy the root `.env.example` to `backend/.env`) and fill in your MySQL and service credentials.

Run:
```bash
python run.py
```
API base URL: `http://localhost:5000/api`

## Render backend deployment
The root `render.yaml` configures Render to use `backend/` as the service root, install `requirements.txt` from that directory, and start the API with Gunicorn on Render's assigned port. Create or sync a Render Blueprint from the repository root, or set the same root directory and commands in an existing Web Service.

Set `DATABASE_URL` to a reachable production MySQL instance, `CORS_ORIGINS` to the deployed frontend origin, and provide the Cloudinary and Razorpay environment variables in Render. The backend does not run database migrations on startup; back up the database before running `python migrate_features.py` from the backend directory if the schema needs the additive feature migration.

## 3. Frontend setup
In another terminal:
```bash
cd frontend
npm install
npm run dev
```
Open the Vite URL shown in the terminal (normally `http://localhost:5173`).

## 4. Configure credentials
- `DATABASE_URL`: MySQL connection string.
- `JWT_SECRET_KEY`: use a long random value.
- Cloudinary: create a free account and copy cloud name, API key and API secret. Upload endpoint returns a clear error if credentials are missing.
- Razorpay: use test keys only. Create an order through `/api/payments/create-order`; `/api/payments/verify` checks the provider signature server-side before marking it paid.
- Set `CORS_ORIGINS` to your frontend origin.

## 5. Main API routes
- `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`
- `GET/POST /api/products`, `GET/PUT/DELETE /api/products/<id>`
- `POST /api/products/<id>/reports`, `POST /api/orders/<id>/reviews`
- `POST/DELETE /api/wishlist/<product_id>`, `GET /api/wishlist`
- `POST /api/orders`, `GET /api/orders`, `PATCH /api/orders/<id>/status`, `POST /api/orders/<id>/cancel`
- `POST /api/uploads/image`
- `GET /api/notifications`, `GET /api/admin/dashboard`
- `POST /api/payments/create-order`, `POST /api/payments/verify`
- `GET /api/health`

All protected routes require `Authorization: Bearer <token>`.

## Important MVP notes
- Product states are `ACTIVE`, `RESERVED`, `SOLD`.
- The backend prevents a seller from buying their own listing and uses a database transaction/row lock where supported to reduce double-purchase races.
- Product and seller ratings are based on verified, delivered orders.
- Product removal is a soft hide; existing orders, reviews, reports and related records remain intact.
- Promote the first administrator locally with `python manage_admin.py promote <registered-email>` from `backend/`.
- Use Razorpay test credentials during development. Production use still needs provider webhooks, refund handling, rate limiting, email verification, audit logs and deployment hardening.

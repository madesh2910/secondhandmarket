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
In MySQL Workbench, create a schema named `secondhand_marketplace` manually. Then open `database/schema.sql` and execute it while that schema is selected. The SQL file intentionally contains no `CREATE DATABASE` or `DROP DATABASE` statements.

For an existing database, back it up and apply `database/migrations/2026_marketplace_features.sql` once. Optional category seed data is in `database/seed.sql`; the full schema also inserts the default categories.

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
- Razorpay: use test keys during development. Checkout verifies the payment signature and confirms captured amount/currency with Razorpay before updating an order. Configure a webhook secret and the `/api/payments/webhook` endpoint for provider event reconciliation.
- Set `CORS_ORIGINS` to your frontend origin.

## 5. Main API routes
- `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`
- `GET/POST /api/products`, `GET/PUT/DELETE /api/products/<id>`, `PATCH /api/products/<id>/status`
- `GET /api/products/recently-viewed?ids=...`
- `POST/DELETE /api/wishlist/<product_id>`, `GET /api/wishlist`
- `POST /api/orders`, `GET/PATCH /api/orders`, `POST /api/orders/<id>/reviews`
- `POST /api/uploads/image`
- `POST /api/payments/create-order`, `POST /api/payments/verify`, `POST /api/payments/webhook`
- `GET /api/seller/dashboard`, `GET/PATCH /api/notifications`
- `POST /api/products/<id>/reports`
- `/api/admin/*` for users, products, reports, and category management (ADMIN role)
- `GET /api/health`

All protected routes require `Authorization: Bearer <token>`.

## 6. Admin account
Register the intended admin user normally, then promote that account using a privileged database connection:
```sql
UPDATE users SET role = 'ADMIN' WHERE email = 'admin@example.com';
```
The user must sign in again to refresh the JWT role claim. Admin endpoints also verify the role against the database.

## 7. Production deployment (Vercel + Render + existing MySQL)
- Back up the existing MySQL database and run `database/migrations/2026_marketplace_features.sql` once. The migration is not intended to be rerun.
- Create the Render service from the root `render.yaml` blueprint. Add the existing database's SQLAlchemy URL plus Cloudinary and Razorpay values through Render's private environment settings.
- Create the Vercel project with `frontend/` as its root directory. Set `VITE_API_URL` to the Render API URL plus `/api`, and `VITE_SOCKET_URL` to the Render API origin.
- Set Render `CORS_ORIGINS` to the exact Vercel production origin, without a trailing slash. Enable HTTPS and WebSocket connections.
- In Razorpay, register `https://<render-service>/api/payments/webhook` and set the matching signing secret as `RAZORPAY_WEBHOOK_SECRET`.
- Configure the first admin account using the SQL in section 6. Keep database and provider credentials only in the providers' secure settings.

The project now includes Vercel and Render deployment configuration, but this workspace has no authenticated Vercel/Render account connection or production MySQL credentials. Therefore, resources cannot be provisioned or a live deployment performed from here. Do not paste credentials into chat.

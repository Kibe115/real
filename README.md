# Kentech Data Solutions

A professional Flask website for selling monthly data packages with M-Pesa STK push checkout.

## Packages
- 30GB — KSh 299 per month
- 50GB — KSh 500 per month

## Features
- Premium green-and-white responsive design
- Package selection page
- M-Pesa phone number checkout form
- STK push initiation endpoint
- M-Pesa callback endpoint
- Payment status polling and success screen
- SQLite/PostgreSQL support
- Clean hooks for bundle provisioning and customer SMS notification

## Important
This project includes the real structure for M-Pesa checkout, but **actual bundle delivery** and **real SMS sending** require extra integrations:
- Bundle fulfillment provider / ISP provisioning API
- SMS provider such as Africa's Talking or Twilio

## Run locally
```bash
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
python app.py
```

## Environment variables
Set these in `.env`:
- `SECRET_KEY`
- `DATABASE_URL`
- `MPESA_CONSUMER_KEY`
- `MPESA_CONSUMER_SECRET`
- `MPESA_SHORTCODE`
- `MPESA_PASSKEY`
- `MPESA_CALLBACK_URL`
- `MPESA_BASE_URL`

Use sandbox for testing:
- `MPESA_BASE_URL=https://sandbox.safaricom.co.ke`

## Production notes
- Use PostgreSQL in production
- Set a public HTTPS callback URL
- Point callback URL to `/api/mpesa/callback`
- Replace `provision_bundles()` with your real bundle-delivery workflow
- Replace `send_customer_message()` with a real messaging provider

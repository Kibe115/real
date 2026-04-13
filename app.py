from __future__ import annotations

import base64
import os
from datetime import datetime
from typing import Optional

import requests
from flask import Flask, jsonify, redirect, render_template, request, url_for
from flask_sqlalchemy import SQLAlchemy
from dotenv import load_dotenv

load_dotenv()

db = SQLAlchemy()


class Payment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    checkout_request_id = db.Column(db.String(120), unique=True, nullable=True)
    merchant_request_id = db.Column(db.String(120), nullable=True)
    mpesa_number = db.Column(db.String(20), nullable=False)
    package_name = db.Column(db.String(50), nullable=False)
    amount = db.Column(db.Integer, nullable=False)
    bundle_size = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(20), default="pending", nullable=False)
    result_code = db.Column(db.String(20), nullable=True)
    result_desc = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


PACKAGES = {
    "30gb": {
        "name": "Monthly 30GB",
        "bundle_size": "30GB",
        "amount": 299,
        "description": "Affordable monthly package for everyday browsing.",
        "success_message": "Congratulations! You have received 30GB internet bundles for one month. Browse bila was na Kentech.",
    },
    "50gb": {
        "name": "Monthly 50GB",
        "bundle_size": "50GB",
        "amount": 500,
        "description": "High-value monthly package for heavier internet use.",
        "success_message": "Congratulations! You have received 50GB internet bundles for one month. Browse bila was na Kentech.",
    },
}


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-secret-key")
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
        "DATABASE_URL", "sqlite:///kentech.db"
    ).replace("postgres://", "postgresql://", 1)
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    db.init_app(app)

    with app.app_context():
        db.create_all()

    @app.context_processor
    def inject_packages() -> dict:
        return {"packages": PACKAGES}

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/buy/<package_key>")
    def buy(package_key: str):
        package = PACKAGES.get(package_key)
        if not package:
            return redirect(url_for("index"))
        return render_template("checkout.html", package=package, package_key=package_key)

    @app.post("/api/stk-push")
    def stk_push():
        payload = request.get_json(silent=True) or request.form
        package_key = (payload.get("package_key") or "").strip().lower()
        phone = normalize_phone(payload.get("phone", ""))
        package = PACKAGES.get(package_key)

        if not package:
            return jsonify({"ok": False, "message": "Invalid package selected."}), 400

        if not is_valid_kenyan_phone(phone):
            return jsonify({"ok": False, "message": "Enter a valid Safaricom M-Pesa number."}), 400

        payment = Payment(
            mpesa_number=phone,
            package_name=package["name"],
            amount=package["amount"],
            bundle_size=package["bundle_size"],
            status="pending",
        )
        db.session.add(payment)
        db.session.commit()

        try:
            stk_response = initiate_stk_push(phone=phone, amount=package["amount"], account_ref=package["name"])
        except Exception as exc:
            payment.status = "failed"
            payment.result_desc = str(exc)
            db.session.commit()
            return jsonify({"ok": False, "message": f"STK push failed: {exc}"}), 500

        payment.checkout_request_id = stk_response.get("CheckoutRequestID")
        payment.merchant_request_id = stk_response.get("MerchantRequestID")
        payment.result_desc = stk_response.get("CustomerMessage") or stk_response.get("ResponseDescription")
        db.session.commit()

        return jsonify(
            {
                "ok": True,
                "message": stk_response.get("CustomerMessage", "STK push sent successfully."),
                "checkout_request_id": payment.checkout_request_id,
                "payment_id": payment.id,
            }
        )

    @app.post("/api/mpesa/callback")
    def mpesa_callback():
        callback_payload = request.get_json(silent=True) or {}
        stk_callback = (
            callback_payload.get("Body", {})
            .get("stkCallback", {})
        )

        checkout_request_id = stk_callback.get("CheckoutRequestID")
        result_code = str(stk_callback.get("ResultCode", ""))
        result_desc = stk_callback.get("ResultDesc", "")

        payment = Payment.query.filter_by(checkout_request_id=checkout_request_id).first()
        if payment:
            payment.result_code = result_code
            payment.result_desc = result_desc
            payment.status = "paid" if result_code == "0" else "failed"
            db.session.commit()

            if payment.status == "paid":
                provision_bundles(payment)
                send_customer_message(payment)

        return jsonify({"ResultCode": 0, "ResultDesc": "Accepted"})

    @app.get("/api/payment-status/<checkout_request_id>")
    def payment_status(checkout_request_id: str):
        payment = Payment.query.filter_by(checkout_request_id=checkout_request_id).first()
        if not payment:
            return jsonify({"ok": False, "message": "Payment not found."}), 404

        success_message = None
        if payment.status == "paid":
            package_key = "30gb" if payment.bundle_size == "30GB" else "50gb"
            success_message = PACKAGES[package_key]["success_message"]

        return jsonify(
            {
                "ok": True,
                "status": payment.status,
                "message": payment.result_desc,
                "success_message": success_message,
                "redirect_url": url_for("success", payment_id=payment.id) if payment.status == "paid" else None,
            }
        )

    @app.get("/success/<int:payment_id>")
    def success(payment_id: int):
        payment = Payment.query.get_or_404(payment_id)
        package_key = "30gb" if payment.bundle_size == "30GB" else "50gb"
        message = PACKAGES[package_key]["success_message"]
        return render_template("success.html", payment=payment, message=message)

    return app


def normalize_phone(phone: str) -> str:
    digits = "".join(ch for ch in str(phone) if ch.isdigit())
    if digits.startswith("0") and len(digits) == 10:
        return f"254{digits[1:]}"
    if digits.startswith("7") and len(digits) == 9:
        return f"254{digits}"
    if digits.startswith("254") and len(digits) == 12:
        return digits
    return digits


def is_valid_kenyan_phone(phone: str) -> bool:
    return len(phone) == 12 and phone.startswith("2547")


def generate_password(shortcode: str, passkey: str, timestamp: str) -> str:
    raw = f"{shortcode}{passkey}{timestamp}".encode("utf-8")
    return base64.b64encode(raw).decode("utf-8")


def get_mpesa_access_token() -> str:
    consumer_key = os.getenv("MPESA_CONSUMER_KEY")
    consumer_secret = os.getenv("MPESA_CONSUMER_SECRET")
    base_url = os.getenv("MPESA_BASE_URL", "https://sandbox.safaricom.co.ke")

    if not consumer_key or not consumer_secret:
        raise RuntimeError("Missing MPESA_CONSUMER_KEY or MPESA_CONSUMER_SECRET environment variables.")

    response = requests.get(
        f"{base_url}/oauth/v1/generate?grant_type=client_credentials",
        auth=(consumer_key, consumer_secret),
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def initiate_stk_push(phone: str, amount: int, account_ref: str) -> dict:
    shortcode = os.getenv("MPESA_SHORTCODE")
    passkey = os.getenv("MPESA_PASSKEY")
    callback_url = os.getenv("MPESA_CALLBACK_URL")
    base_url = os.getenv("MPESA_BASE_URL", "https://sandbox.safaricom.co.ke")

    if not all([shortcode, passkey, callback_url]):
        raise RuntimeError("Missing MPESA_SHORTCODE, MPESA_PASSKEY, or MPESA_CALLBACK_URL.")

    token = get_mpesa_access_token()
    timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    password = generate_password(shortcode, passkey, timestamp)

    payload = {
        "BusinessShortCode": shortcode,
        "Password": password,
        "Timestamp": timestamp,
        "TransactionType": "CustomerPayBillOnline",
        "Amount": amount,
        "PartyA": phone,
        "PartyB": shortcode,
        "PhoneNumber": phone,
        "CallBackURL": callback_url,
        "AccountReference": account_ref,
        "TransactionDesc": f"Payment for {account_ref}",
    }

    response = requests.post(
        f"{base_url}/mpesa/stkpush/v1/processrequest",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()

    if data.get("ResponseCode") != "0":
        raise RuntimeError(data.get("errorMessage") or data.get("ResponseDescription") or "Unexpected STK response")

    return data


def provision_bundles(payment: Payment) -> None:
    """
    Hook for real bundle fulfillment.
    Replace with your ISP / reseller / Safaricom-approved provisioning workflow.
    """
    return None


def send_customer_message(payment: Payment) -> None:
    """
    Hook for sending SMS / WhatsApp / email notification after successful payment.
    Integrate Africa's Talking, Twilio, or your preferred messaging provider here.
    """
    return None


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)

# Same shop, after I went round closing the holes.
import hashlib
import hmac
import json
import os
import sqlite3
import threading
import time

import requests
from dotenv import load_dotenv
from flask import Flask, abort, redirect, render_template, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.exceptions import HTTPException

load_dotenv()
KEY_ID = os.environ["RAZORPAY_KEY_ID"]
KEY_SECRET = os.environ["RAZORPAY_KEY_SECRET"]
WEBHOOK_SECRET = os.environ["RAZORPAY_WEBHOOK_SECRET"]  # not the same thing as KEY_SECRET
WEBHOOK_PATH = os.environ["WEBHOOK_PATH"]

# prices are in paise, so 499900 is Rs 4,999
ITEMS = {
    "jacket": {"name": "Denim jacket", "price": 499900, "about": "Blue, two pockets, brass buttons."},
    "shoes": {"name": "Canvas shoes", "price": 249900, "about": "Red, rubber sole, white laces."},
    "bag": {"name": "Backpack", "price": 189900, "about": "Green, one big pocket, fits a laptop."},
}

app = Flask(__name__)
limiter = Limiter(get_remote_address, app=app, storage_uri="memory://")


def db():
    con = sqlite3.connect("safe.db", isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, name TEXT, item TEXT, amount INTEGER, status TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS boxes (order_id TEXT PRIMARY KEY)")
    return con


def send_email(order_id):
    time.sleep(6)  # not a real email, just pretending to be a slow one
    print("emailed the customer about", order_id)


def signature_ok(message, secret, signature):
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())


def mark_paid(payment):
    if payment["currency"] != "INR":
        return
    con = db()
    con.execute("BEGIN IMMEDIATE")
    # Only changes a row if the amount is right and we haven't done this order before.
    # So the same payment can turn up ten times and still only one box goes out.
    changed = con.execute(
        "UPDATE orders SET status = 'paid' WHERE id = ? AND amount = ? AND status != 'paid'",
        (payment["order_id"], payment["amount"]),
    ).rowcount
    if changed:
        con.execute("INSERT INTO boxes VALUES (?)", (payment["order_id"],))
    con.execute("COMMIT")
    if changed:
        # email in the background, Razorpay only waits 5 seconds for us
        threading.Thread(target=send_email, args=(payment["order_id"],)).start()


@app.get("/")
def home():
    return render_template("home.html", items=ITEMS)


@app.get("/about")
def about():
    return render_template("about.html")


@app.get("/item/<item_id>")
def item(item_id):
    if item_id not in ITEMS:
        abort(404)
    return render_template("item.html", id=item_id, item=ITEMS[item_id])


@app.post("/checkout")
@limiter.limit("5 per minute")
def checkout():
    item_id = request.form["item"]
    name = request.form["name"][:50]
    if item_id not in ITEMS:
        abort(404)
    amount = ITEMS[item_id]["price"]  # our price, whatever the browser says

    reply = requests.post(
        "https://api.razorpay.com/v1/orders",
        auth=(KEY_ID, KEY_SECRET),
        json={"amount": amount, "currency": "INR"},
        timeout=10,
    )
    reply.raise_for_status()
    order_id = reply.json()["id"]

    db().execute("INSERT INTO orders VALUES (?, ?, ?, ?, 'not paid')",
                 (order_id, name, ITEMS[item_id]["name"], amount))
    return render_template("checkout.html", id=item_id, item=ITEMS[item_id], amount=amount,
                           order_id=order_id, key_id=KEY_ID)


# the customer's browser comes here after paying
@app.post("/payment-success")
def payment_success():
    order_id = request.form["razorpay_order_id"]
    payment_id = request.form["razorpay_payment_id"]
    message = f"{order_id}|{payment_id}".encode()
    if not signature_ok(message, KEY_SECRET, request.form["razorpay_signature"]):
        abort(400)

    # Still not "paid". That word has to come from Razorpay's server, not a browser.
    db().execute("UPDATE orders SET status = 'confirming' WHERE id = ? AND status != 'paid'", (order_id,))
    return redirect("/order?id=" + order_id)


# Razorpay's server comes here after a payment
@app.post(WEBHOOK_PATH)
def webhook():
    body = request.get_data()  # the raw bytes. Parse first and the signature won't match
    if not signature_ok(body, WEBHOOK_SECRET, request.headers.get("X-Razorpay-Signature", "")):
        abort(400)

    event = json.loads(body)
    too_old = time.time() - event["created_at"] > 24 * 60 * 60  # they retry for 24 hours
    if event["event"] == "payment.captured" and not too_old:
        mark_paid(event["payload"]["payment"]["entity"])
    return "ok"


# For when the webhook doesn't show up (it can't reach localhost): go and ask Razorpay
@app.post("/check")
@limiter.limit("10 per minute")
def check():
    order_id = request.form["id"]
    if db().execute("SELECT 1 FROM orders WHERE id = ?", (order_id,)).fetchone() is None:
        abort(404)
    reply = requests.get(f"https://api.razorpay.com/v1/orders/{order_id}/payments",
                         auth=(KEY_ID, KEY_SECRET), timeout=10)
    reply.raise_for_status()
    payments = reply.json()["items"]
    for payment in payments:
        print("Razorpay says", payment["id"], "is", payment["status"])
        if payment["status"] == "captured":
            mark_paid(payment)
    if payments and all(p["status"] == "failed" for p in payments):
        db().execute("UPDATE orders SET status = 'failed' WHERE id = ? AND status != 'paid'", (order_id,))
    return redirect("/order?id=" + order_id)


@app.get("/order")
def order():
    row = db().execute("SELECT * FROM orders WHERE id = ?", (request.args["id"],)).fetchone()
    if row is None:
        abort(404)
    boxes = db().execute("SELECT COUNT(*) FROM boxes WHERE order_id = ?", (row["id"],)).fetchone()[0]
    return render_template("order.html", orders=[{**row, "boxes": boxes}], can_check=row["status"] != "paid")


@app.errorhandler(HTTPException)
def oops(error):
    return render_template("oops.html", code=error.code), error.code


if __name__ == "__main__":
    app.run(port=5051)

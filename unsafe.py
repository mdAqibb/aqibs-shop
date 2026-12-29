# The shop with no security. Keep this one on your own laptop.
import os
import sqlite3
import time

import requests
from dotenv import load_dotenv
from flask import Flask, redirect, render_template, request
from markupsafe import Markup

load_dotenv()
KEY_ID = os.environ["RAZORPAY_KEY_ID"]
KEY_SECRET = os.environ["RAZORPAY_KEY_SECRET"]

# prices are in paise, so 499900 is Rs 4,999
ITEMS = {
    "jacket": {"name": "Denim jacket", "price": 499900, "about": "Blue, two pockets, brass buttons."},
    "shoes": {"name": "Canvas shoes", "price": 249900, "about": "Red, rubber sole, white laces."},
    "bag": {"name": "Backpack", "price": 189900, "about": "Green, one big pocket, fits a laptop."},
}

app = Flask(__name__)


def db():
    con = sqlite3.connect("unsafe.db", isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE IF NOT EXISTS orders (id TEXT, name TEXT, item TEXT, amount INTEGER, status TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS boxes (order_id TEXT)")
    return con


def send_email(order_id):
    time.sleep(6)  # not a real email, just pretending to be a slow one
    print("emailed the customer about", order_id)


@app.get("/")
def home():
    return render_template("home.html", items=ITEMS)


@app.get("/about")
def about():
    return render_template("about.html")


@app.get("/item/<item_id>")
def item(item_id):
    # the price goes into the form as a hidden field... and comes back from the browser
    return render_template("item.html", id=item_id, item=ITEMS[item_id], price_in_form=True)


@app.post("/checkout")
def checkout():
    item_id = request.form["item"]
    name = request.form["name"]
    amount = int(request.form["amount"])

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
    db().execute("UPDATE orders SET status = 'paid' WHERE id = ?", (order_id,))
    return redirect("/order?id=" + order_id)


# Razorpay's server comes here after a payment. Or anyone else who finds it.
@app.post("/webhook")
def webhook():
    event = request.json
    if event["event"] == "payment.captured":
        order_id = event["payload"]["payment"]["entity"]["order_id"]
        db().execute("UPDATE orders SET status = 'paid' WHERE id = ?", (order_id,))
        db().execute("INSERT INTO boxes VALUES (?)", (order_id,))  # ship it
        send_email(order_id)
    return "ok"


@app.get("/order")
def order():
    order_id = request.args["id"]
    orders = []
    for row in db().execute(f"SELECT * FROM orders WHERE id = '{order_id}'").fetchall():
        boxes = db().execute("SELECT COUNT(*) FROM boxes WHERE order_id = ?", (row["id"],)).fetchone()[0]
        # Markup() tells Flask the name is safe HTML. It really isn't.
        orders.append({**row, "name": Markup(row["name"]), "boxes": boxes})
    return render_template("order.html", orders=orders)


if __name__ == "__main__":
    app.run(port=5050)

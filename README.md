# Aqib's Shop

My very real shop. It sells a jacket, some shoes and a bag, and you can't actually buy any of them.

I'm learning payment security, and I wanted to know what goes wrong when a shop connects to a payment gateway and trusts it a bit too much. So there are two shops in here. They look the same. `unsafe.py` believes whatever you tell it. `safe.py` checks first.

Payments go through Razorpay in test mode, so no real money moves.

## Running it

You need Python and a Razorpay account. Signing up is enough, you can skip the KYC part. Switch the dashboard to Test Mode and generate an API key. Copy the secret when it shows up, because you only see it once.

```
git clone https://github.com/mdAqibb/aqibs-shop.git
cd aqibs-shop
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Put your keys in `.env`. The webhook secret and path can be anything, just don't leave them as they are.

Then open two terminals (run `source venv/bin/activate` in both):

```
python unsafe.py     # http://127.0.0.1:5050
python safe.py       # http://127.0.0.1:5051
```

To pay, use the UPI ID `success@razorpay`. `failure@razorpay` fails on purpose, try that one too. There's also a test card, `4100 2800 0000 1007`, with any future expiry, any CVV and any 4 digit OTP.

In the safe shop your order will sit on "confirming". That's because Razorpay can't call your laptop to say the money came in. Press **Check with Razorpay** and the shop goes and asks.

## Breaking it

Start with the unsafe shop, then try the same thing on the safe one. Only do this to your own copy please.

For most of these you need an order number. Pick something, press Buy, and it's under the payment button. You don't have to pay. Save it in your terminal:

```
ORDER=order_paste_yours_here
```

### A jacket for 1 rupee

Open the jacket page, right click the Buy button and hit Inspect. Just above it there's a hidden input called `amount` with 499900 in it (that's in paise). Change it to 100 and press Buy.

The safe shop doesn't have that field. You can add one yourself, it won't care. It looks the price up on its own.

### Paying without paying

After a payment, your browser tells the shop "I paid". So just say it:

```
curl -X POST http://127.0.0.1:5050/payment-success -d "razorpay_order_id=$ORDER"
```

Refresh the order page. Paid, apparently.

Make a new order on the safe shop and it wants a signature, so give it a made up one:

```
curl -i -X POST http://127.0.0.1:5051/payment-success \
  -d "razorpay_order_id=$ORDER" -d "razorpay_payment_id=pay_fake" -d "razorpay_signature=fake"
```

You get a 400. The real signature is made with your key secret, and an attacker doesn't have that.

### Pretending to be Razorpay

Razorpay tells the shop about payments through a webhook, which is only a URL. Anyone can send things to a URL.

```
curl -X POST http://127.0.0.1:5050/webhook -H "Content-Type: application/json" \
  -d '{"event":"payment.captured","payload":{"payment":{"entity":{"order_id":"'$ORDER'"}}}}'
```

Look at "Boxes shipped" on the order page. Now send it again. And again. One order, three boxes, zero rupees.

It also takes 6 seconds to answer each time, because the shop sends a (pretend) email before replying. Razorpay only waits 5 seconds and then sends the webhook again. So on a slow day this shop ships twice to honest customers too, no attacker needed.

### Replaying a real webhook

The safe shop throws out the fake one above. But what if somebody gets hold of a real webhook, signature and all, and sends it again?

You have the secret, so you can make a genuine one. This is for a jacket order on the safe shop:

```
source .env
BODY='{"event":"payment.captured","created_at":'$(date +%s)',"payload":{"payment":{"entity":{"order_id":"'$ORDER'","amount":499900,"currency":"INR"}}}}'
SIG=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$RAZORPAY_WEBHOOK_SECRET" | awk '{print $NF}')

curl -X POST "http://127.0.0.1:5051$WEBHOOK_PATH" -H "X-Razorpay-Signature: $SIG" -d "$BODY"
```

Run that last line as many times as you like. It says ok every time, and still only one box goes out.

The signature doesn't help here, because it's a real one. My plan was to use a timestamp and reject old webhooks. The shop does that, but Razorpay keeps retrying for 24 hours, so I can't reject anything newer than that. What actually stops the replay is the shop remembering that it already shipped this order.

### Reading everyone's orders

```
http://127.0.0.1:5050/order?id=' OR '1'='1
```

Paste that in the browser. Every order in the shop, names included. Classic SQL injection. On 5051 you get "We don't have that".

### Putting a script in your name

Buy something and use this as your name:

```
<script>alert("hi")</script>
```

Then click the order number. The unsafe shop runs it. The safe one just thinks you have a strange name.

### Spamming checkout

```
for i in {1..10}; do
  curl -s -o /dev/null -w "%{http_code}\n" -X POST http://127.0.0.1:5051/checkout -d "item=bag&name=bot&amount=189900"
done
```

The safe shop lets 5 through in a minute, then you get 429s. Change 5051 to 5050 and all of them go through, and each one is a call to Razorpay with your key.

## If you want the real webhook

Razorpay needs a public address to call, so you'd have to run a tunnel to port 5051. Their docs suggest zrok (ngrok.io is blocked). Add the tunnel address plus your `WEBHOOK_PATH` in the dashboard under Webhooks, use the same secret as in `.env`, and pick `payment.captured`. Turn the tunnel off when you're done.

## What's still not great

The email is sent from a background thread, so if the server dies the email dies with it. "Check with Razorpay" should happen by itself and not need a button. And there's no login, so anyone with an order number can see that order.

Please don't put `unsafe.py` on the internet.

---

I wrote about how all of this works [on Medium](https://medium.com/@mo-aqib). If I got something wrong, open an issue and tell me.

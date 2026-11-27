import os
import threading
from flask import Flask
from trading_bot import AutomatedTradingEngine

app = Flask(__name__)
engine = None

def start_bot_thread():
    global engine
    engine = AutomatedTradingEngine(initial_balance=50000.0)
    engine.run_live_loop()

# Start trading engine in persistent background thread
t = threading.Thread(target=start_bot_thread, daemon=True)
t.start()

@app.route('/')
def home():
    bal = engine.balance if engine else 50000.0
    pos = f"{engine.position['type']} ({engine.position['qty']} sh)" if engine and engine.position else "No Active Trade"
    return f"""
    <html>
    <head><title>Quant Trading Engine</title></head>
    <body style="background:#0d1117; color:#f0f6fc; font-family:sans-serif; text-align:center; padding-top:50px;">
        <h1>🚀 Quant Engine Cloud Bot (QQQ 30m)</h1>
        <p style="color:#58a6ff; font-size:18px;">Status: <b>ONLINE & MONITORING (New York Session)</b></p>
        <p style="font-size:20px;">Virtual Balance: <b>${bal:,.2f}</b></p>
        <p style="color:#8b949e;">Active Position: {pos}</p>
        <p style="color:#2ea043; font-size:14px;">Running 24/7 on Cloud Server</p>
    </body>
    </html>
    """

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 10000))
    app.run(host='0.0.0.0', port=port)

"""
NQ / QQQ Automated Algorithmic Trading Bot (30-Minute Institutional Version)
Architecture:
- Strategy: Multi-EMA Trend Pullback + ADX Trend Strength Filter + ATR Dynamic Risk Management
- Timeframe: 30-minute candles (Institutional Noise Reduction)
- Market Focus: New York Session (14:30 - 21:00 UTC / 9:30 AM - 4:00 PM EST)
- Auto-Pilot Schedule: Automatically stands by and wakes up at 14:00 UTC every weekday!
- 100% Automated Execution: Automatically enters and manages trades on good setups.
- Real-Time Protection: Checks SL and TP live every 60 seconds for instant profit exits.
- Anti-Sleep: Automatic Windows kernel keep-awake lock while running.
- State Persistence: Automatically saves balance and active positions to disk.
"""

import time
import os
import sys
import json
import warnings
import ctypes
from datetime import datetime, timezone

warnings.filterwarnings('ignore')

import requests
import pandas as pd
import numpy as np

# Configurable Parameters
SYMBOL = "QQQ"
TIMEFRAME = "30m"
HISTORICAL_RANGE = "60d"
INITIAL_CAPITAL = 50000.0
RISK_PER_TRADE_PCT = 0.02
FAST_EMA_LEN = 20
SLOW_EMA_LEN = 50
MACRO_EMA_LEN = 200
ATR_LEN = 14
ADX_LEN = 14
ADX_THRESHOLD = 20.0
SL_ATR_MULT = 1.5
TP_ATR_MULT = 2.5

# Windows Anti-Sleep Keep-Awake Flag
try:
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
except Exception:
    pass


class AutomatedTradingEngine:
    def __init__(self, initial_balance=50000.0):
        self.base_dir = os.path.dirname(os.path.abspath(__file__))
        self.log_file = os.path.join(self.base_dir, "trade_log.txt")
        self.state_file = os.path.join(self.base_dir, "bot_state.json")
        self.balance = initial_balance
        self.position = None
        self.load_state()

    def save_state(self):
        state = {
            "balance": self.balance,
            "position": self.position,
            "last_saved": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=4)

    def load_state(self):
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    state = json.load(f)
                    self.balance = state.get("balance", INITIAL_CAPITAL)
                    self.position = state.get("position", None)
                    print(f"[RESTORATION] Loaded saved state: Balance = ${self.balance:.2f} | Active Position = {self.position is not None}")
            except Exception:
                pass
        
    def log(self, message):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_msg = f"[{timestamp}] {message}"
        print(log_msg)
        sys.stdout.flush()
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(log_msg + "\n")

    def fetch_live_data(self):
        """Fetches latest 30-minute candles with 60 days of historical data."""
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{SYMBOL}?interval={TIMEFRAME}&range={HISTORICAL_RANGE}"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.status_code != 200:
                return pd.DataFrame()
            
            data = resp.json()
            result = data['chart']['result'][0]
            timestamps = result.get('timestamp', [])
            if not timestamps:
                return pd.DataFrame()
                
            quote = result['indicators']['quote'][0]
            df = pd.DataFrame({
                'Open': quote.get('open', []),
                'High': quote.get('high', []),
                'Low': quote.get('low', []),
                'Close': quote.get('close', []),
                'Volume': quote.get('volume', [])
            }, index=pd.to_datetime(timestamps, unit='s'))

            df = df.dropna(subset=['Close', 'High', 'Low'])
            return df
        except Exception:
            return pd.DataFrame()

    def calculate_indicators(self, df):
        """Calculates 20/50/200 EMA, ATR, and ADX."""
        df['ema_fast'] = df['Close'].ewm(span=FAST_EMA_LEN, adjust=False).mean()
        df['ema_slow'] = df['Close'].ewm(span=SLOW_EMA_LEN, adjust=False).mean()
        df['ema_macro'] = df['Close'].ewm(span=MACRO_EMA_LEN, adjust=False).mean()

        high_low = df['High'] - df['Low']
        high_close = (df['High'] - df['Close'].shift()).abs()
        low_close = (df['Low'] - df['Close'].shift()).abs()
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        df['atr'] = tr.rolling(window=ATR_LEN).mean()

        up_move = df['High'] - df['High'].shift()
        down_move = df['Low'].shift() - df['Low']
        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

        tr_smooth = tr.rolling(window=ADX_LEN).mean()
        plus_di = 100 * (pd.Series(plus_dm, index=df.index).rolling(window=ADX_LEN).mean() / tr_smooth)
        minus_di = 100 * (pd.Series(minus_dm, index=df.index).rolling(window=ADX_LEN).mean() / tr_smooth)
        dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di)
        df['adx'] = dx.rolling(window=ADX_LEN).mean()

        return df

    def evaluate_signals(self, df):
        """Evaluates entry signals and executes automatically in real time."""
        if len(df) < MACRO_EMA_LEN + 1:
            return

        prev = df.iloc[-2]
        curr = df.iloc[-1]

        price = float(curr['Close'])
        atr = float(curr['atr'])
        adx = float(curr['adx'])
        ema_fast = float(curr['ema_fast'])
        ema_slow = float(curr['ema_slow'])
        ema_macro = float(curr['ema_macro'])

        # 1. Manage Active Position (Real-time Stop Loss & Take Profit exit)
        if self.position is not None:
            pos_type = self.position['type']
            sl = self.position['sl']
            tp = self.position['tp']
            qty = self.position['qty']
            entry_price = self.position['entry_price']

            if pos_type == 'LONG':
                if curr['Low'] <= sl:
                    pnl = (sl - entry_price) * qty
                    self.balance += pnl
                    self.log(f"🛑 STOP LOSS HIT (LONG) at ${sl:.2f} | Loss: ${pnl:.2f} | Balance: ${self.balance:.2f}")
                    self.position = None
                    self.save_state()
                elif curr['High'] >= tp:
                    pnl = (tp - entry_price) * qty
                    self.balance += pnl
                    self.log(f"🎯 TAKE PROFIT HIT (LONG) at ${tp:.2f} | Profit: +${pnl:.2f} | Balance: ${self.balance:.2f}")
                    self.position = None
                    self.save_state()

            elif pos_type == 'SHORT':
                if curr['High'] >= sl:
                    pnl = (entry_price - sl) * qty
                    self.balance += pnl
                    self.log(f"🛑 STOP LOSS HIT (SHORT) at ${sl:.2f} | Loss: ${pnl:.2f} | Balance: ${self.balance:.2f}")
                    self.position = None
                    self.save_state()
                elif curr['Low'] <= tp:
                    pnl = (entry_price - tp) * qty
                    self.balance += pnl
                    self.log(f"🎯 TAKE PROFIT HIT (SHORT) at ${tp:.2f} | Profit: +${pnl:.2f} | Balance: ${self.balance:.2f}")
                    self.position = None
                    self.save_state()

        # 2. Check for New 30-Minute Entry Conditions (Automated Execution)
        if self.position is None:
            is_trending = adx > ADX_THRESHOLD
            long_condition = is_trending and (price > ema_macro) and (price > ema_slow) and (prev['Close'] <= prev['ema_fast']) and (curr['Close'] > curr['ema_fast'])
            short_condition = is_trending and (price < ema_macro) and (price < ema_slow) and (prev['Close'] >= prev['ema_fast']) and (curr['Close'] < curr['ema_fast'])

            if long_condition:
                sl = price - (atr * SL_ATR_MULT)
                tp = price + (atr * TP_ATR_MULT)
                risk_per_share = max(0.1, price - sl)
                shares = max(1, int((self.balance * RISK_PER_TRADE_PCT) / risk_per_share))
                self.position = {
                    'type': 'LONG',
                    'entry_price': price,
                    'qty': shares,
                    'sl': sl,
                    'tp': tp,
                    'time': str(curr.name)
                }
                self.log(f"🟢 [AUTOMATED EXECUTION] ENTER LONG: {shares} shares @ ${price:.2f} | SL: ${sl:.2f} | TP: ${tp:.2f}")
                self.save_state()

            elif short_condition:
                sl = price + (atr * SL_ATR_MULT)
                tp = price - (atr * TP_ATR_MULT)
                risk_per_share = max(0.1, sl - price)
                shares = max(1, int((self.balance * RISK_PER_TRADE_PCT) / risk_per_share))
                self.position = {
                    'type': 'SHORT',
                    'entry_price': price,
                    'qty': shares,
                    'sl': sl,
                    'tp': tp,
                    'time': str(curr.name)
                }
                self.log(f"🔴 [AUTOMATED EXECUTION] ENTER SHORT: {shares} shares @ ${price:.2f} | SL: ${sl:.2f} | TP: ${tp:.2f}")
                self.save_state()

    def run_live_loop(self):
        """Continuously monitors 30m candles with smart 24/7 session auto-scheduler."""
        self.log(f"=== QUANT BOT AUTO-PILOT RUNNING on {SYMBOL} ({TIMEFRAME}) ===")
        self.log(f"Virtual Account Balance: ${self.balance:.2f}")
        self.log(f"Strategy: 30-Min Trend Pullback | Auto-Schedule: 14:00 - 21:00 UTC")
        print("-" * 68)

        was_active_session = None

        while True:
            try:
                now_utc = datetime.now(timezone.utc)
                is_weekend = now_utc.weekday() >= 5
                
                # Active session: Monday to Friday from 14:00 to 21:00 UTC
                is_session = (not is_weekend) and (14 <= now_utc.hour < 21)

                if is_session != was_active_session:
                    if is_session:
                        self.log("🔔 [SESSION OPEN] New York Session Active! Starting 30m candle analysis...")
                    else:
                        if not is_weekend:
                            self.log("🌙 [SESSION CLOSED] New York bell closed. Entering standby until tomorrow 14:00 UTC...")
                    was_active_session = is_session

                # If outside session hours and no active position, sleep peacefully
                if not is_session and self.position is None:
                    status_text = "Weekend (Market Closed)" if is_weekend else "Off-Hours Standby (Resuming at 14:00 UTC)"
                    print(f"[{datetime.now().strftime('%H:%M:%S')}] ⏳ {status_text} | Balance: ${self.balance:.2f}    ", end="\r")
                    sys.stdout.flush()
                    time.sleep(60)
                    continue

                # When session is active (or if holding an active position that needs monitoring):
                df = self.fetch_live_data()
                if not df.empty and len(df) > MACRO_EMA_LEN:
                    df = self.calculate_indicators(df)
                    latest = df.iloc[-1]
                    price = float(latest['Close'])
                    adx = float(latest['adx'])
                    
                    self.evaluate_signals(df)
                    pos_str = f"Active Trade: {self.position['type']} ({self.position['qty']} sh)" if self.position else "Scanning for 30m setup..."
                    print(f"[{datetime.now().strftime('%H:%M:%S')}] QQQ (30m): ${price:.2f} | ADX: {adx:.1f} | {pos_str} | Balance: ${self.balance:.2f}    ", end="\r")
                    sys.stdout.flush()
                else:
                    print(f"[{datetime.now().strftime('%H:%M:%S')}] Loading market feed...    ", end="\r")
                    sys.stdout.flush()

                time.sleep(60)

            except KeyboardInterrupt:
                self.log("Bot stopped by user.")
                break
            except Exception as e:
                self.log(f"Notice: {e}")
                time.sleep(30)


if __name__ == "__main__":
    engine = AutomatedTradingEngine(initial_balance=INITIAL_CAPITAL)
    
    print("="*68)
    print("      QUANT ENGINE: 24/7 AUTO-PILOT TRADING BOT (NQ/QQQ - 30M)")
    print("="*68)
    print("Features: Auto-Schedule (14:00 UTC) | 100% Automated Execution | Anti-Sleep")
    print("Starting Live Monitor in 3 seconds... (Press Ctrl+C to stop)\n")
    time.sleep(3)
    engine.run_live_loop()

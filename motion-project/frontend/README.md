# MOTION BOT — Setup Guide

## Files
```
config.py       ← edit this before running anything
bot.py          ← trading bot, runs 24/7
server.py       ← backend API (replaces your existing server.py)
bot_panel.html  ← Motion UI panel, open in browser
```

## Step 1 — Install dependencies
```bash
pip install flask flask-cors
```

## Step 2 — Configure
Open `config.py` and set:
```python
API_KEY    = "your_binance_api_key"
API_SECRET = "your_binance_api_secret"
TESTNET    = True          # keep True until you're ready to go live
RISK_PER_TRADE_USDT = 20  # dollars risked per trade
```

## Step 3 — Get Binance API keys
1. Log into Binance → Profile → API Management
2. Create new API key → label it "motion_bot"
3. Enable: Read, Futures trading
4. Disable: Withdrawals (never needed)
5. Whitelist your IP for safety
6. Paste key + secret into config.py

## Step 4 — Test on Testnet first
- Set TESTNET = True in config.py
- Get testnet keys from: https://testnet.binancefuture.com
- Run the bot, watch it place fake trades for a week
- Only switch TESTNET = False when you're confident

## Step 5 — Run
Open two terminals:

Terminal 1 — backend:
```bash
python server.py
```

Terminal 2 — bot:
```bash
python bot.py
```

Then open `bot_panel.html` in your browser.

## Step 6 — VPS deployment (when ready to go live)
```bash
# Install screen to keep processes alive after you disconnect
sudo apt install screen

# Start server
screen -S server
python server.py
# Ctrl+A then D to detach

# Start bot
screen -S bot
python bot.py
# Ctrl+A then D to detach

# Re-attach anytime with:
screen -r bot
screen -r server
```

## How the bot works
- Checks funding rates every 60 seconds
- 6 minutes before each 8-hour settlement (00:00, 08:00, 16:00 UTC):
  - If funding >= +0.10% → SHORT (overleveraged longs, expect reversion down)
  - If funding <= -0.05% → LONG (overleveraged shorts, expect reversion up)
- Entry: market order at mark price
- SL: 1.5% from entry
- TP: 3.75% from entry (1:2.5 R:R)
- Position sized so you always risk exactly RISK_PER_TRADE_USDT dollars
- Max 2 trades open at once
- All trades logged to bot_trades.json

## Changing risk per trade
Edit config.py:
```python
RISK_PER_TRADE_USDT = 20   # $20 per trade on $1,000 account
# or
RISK_PER_TRADE_USDT = 50   # $50 per trade on $2,500 account
# or
RISK_PER_TRADE_USDT = 200  # $200 per trade on $10,000 account
```
Restart bot.py after any config change.

## Monitoring
- bot_panel.html refreshes every 30 seconds automatically
- bot.log — full activity log
- bot_trades.json — every trade, one per line
- bot_status.json — current state, read by the UI

## Safety rules
- NEVER enable withdrawal permissions on the API key
- NEVER share config.py (contains your keys)
- Start with TESTNET = True for at least 1-2 weeks
- Start with small risk amount even on live
- Check the panel once or twice a day to confirm it's running
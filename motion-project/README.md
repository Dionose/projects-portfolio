# ApexSignal — Local Trading Dashboard
Real Yahoo Finance data · TradingView Lightweight Charts · AI signals

---

## Setup (takes ~2 minutes)

### 1. Install Python dependencies
```bash
pip install yfinance flask flask-cors
```

### 2. Start the backend
```bash
cd backend
python server.py
```
You'll see: ✅  ApexSignal backend running on http://localhost:5000

### 3. Open the frontend
Open `frontend/index.html` directly in your browser.
(Just double-click it, or drag it into Chrome/Firefox)

That's it. The chart loads real live data from Yahoo Finance.

---

## What you get

### Chart
- Real OHLCV candlestick data from Yahoo Finance
- Scrollable and zoomable — scroll back through years of history
- EMA20 / EMA50 overlays
- Bollinger Bands overlay
- Volume bars

### Timeframes
- 5m, 15m, 1h — intraday data
- 1D — daily candles, 5 years of history
- 1W — weekly candles, 10 years of history

### Assets
- Crypto: BTC, ETH, SOL, BNB, XRP
- Stocks: AAPL, TSLA, NVDA, MSFT, GOOGL
- Forex: EUR/USD, GBP/USD, JPY/USD, AUD/USD, CAD/USD

### Signal Modes
- **Conservative** — only fires on very high-confidence confluences
- **Balanced** — moderate confidence, good for most traders
- **Aggressive** — catches more moves, more noise too

### Signals on chart
- Green ↑ arrow = BUY signal
- Red ↓ arrow = SELL signal
- Yellow ● = AVOID (market indecision)
- Dot next to marker = backtest outcome (green=correct, red=wrong)

### Backtest panel
5-candle lookahead backtest shows win rate, wins, and avg move
so you can compare modes and find which works best per asset.

### AI Analysis
Click any signal marker → right panel shows:
- Why the system fired this signal (reason chips)
- Plain-English AI explanation from Claude
- Backtest outcome (was it right?)

---

## Adding more symbols
Edit the SYMBOLS object in `frontend/index.html`.
Any Yahoo Finance ticker works — e.g. "META", "AMZN", "BTCUSDT" etc.

## Troubleshooting
- **Blank chart**: Make sure `python server.py` is running first
- **CORS error**: Backend must be on port 5000
- **No data for symbol**: Check the ticker is valid on finance.yahoo.com

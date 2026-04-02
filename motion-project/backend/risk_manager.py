"""
MOTION Risk Manager
─────────────────────────────────────────────────────────────────
Pre-trade safety layer. Called by mt5_bridge.py before every order.
All limits are set in config.py — edit there to change thresholds.

Checks performed before every order:
  1. Daily loss limit     — stop trading today if realized loss >= MAX_DAILY_LOSS
  2. Max total drawdown   — stop all trading if balance dropped >= MAX_TOTAL_DRAWDOWN from peak
  3. Concurrent positions — never more than MAX_CONCURRENT_TRADES open at once
  4. Duplicate pair       — never open a second position on the same pair

Also tracks:
  - Peak balance (for drawdown calculation)
  - Daily P&L reset at midnight UTC
  - Per-pair position state

Usage in mt5_bridge.py:
    from risk_manager import RiskManager
    rm = RiskManager()
    allowed, reason = rm.check(sym)
    if not allowed:
        log(f"Order blocked: {reason}")
        return
"""

import json
import time
import threading
from datetime import datetime, timezone, date

try:
    import MetaTrader5 as mt5
    MT5_AVAILABLE = True
except ImportError:
    MT5_AVAILABLE = False

import config as cfg

class RiskManager:

    def __init__(self):
        self._lock         = threading.Lock()
        self._peak_balance = None     # highest balance seen — for drawdown calc
        self._daily_pnl    = 0.0      # realized P&L today (resets at midnight UTC)
        self._daily_date   = None     # date of last reset
        self._trade_count  = 0        # trades placed today
        self._halted       = False    # True = all trading stopped (drawdown breach)
        self._halted_reason= ""
        self._state_file   = "risk_state.json"
        self._load_state()

    # ── State persistence ─────────────────────────────────────

    def _save_state(self):
        try:
            with open(self._state_file, "w") as f:
                json.dump({
                    "peak_balance":  self._peak_balance,
                    "daily_pnl":     self._daily_pnl,
                    "daily_date":    str(self._daily_date),
                    "trade_count":   self._trade_count,
                    "halted":        self._halted,
                    "halted_reason": self._halted_reason,
                }, f, indent=2)
        except Exception as e:
            print(f"[RiskManager] State save failed: {e}")

    def _load_state(self):
        try:
            with open(self._state_file) as f:
                data = json.load(f)
            self._peak_balance  = data.get("peak_balance")
            self._daily_pnl     = data.get("daily_pnl", 0.0)
            self._trade_count   = data.get("trade_count", 0)
            self._halted        = data.get("halted", False)
            self._halted_reason = data.get("halted_reason", "")
            saved_date          = data.get("daily_date")
            self._daily_date    = date.fromisoformat(saved_date) if saved_date else None
            print(f"[RiskManager] State loaded — peak: ${self._peak_balance:,.2f}" if self._peak_balance else "[RiskManager] Fresh start")
            if self._halted:
                print(f"[RiskManager] ⚠ HALTED from previous session: {self._halted_reason}")
        except FileNotFoundError:
            print("[RiskManager] No saved state — fresh start")
        except Exception as e:
            print(f"[RiskManager] State load failed: {e}")

    # ── MT5 account data ──────────────────────────────────────

    def _get_account_info(self):
        """Fetch live balance and equity from MT5."""
        if not MT5_AVAILABLE:
            # Dry run — return simulated values
            return {
                "balance":    cfg.ACCOUNT_BALANCE,
                "equity":     cfg.ACCOUNT_BALANCE,
                "margin":     0.0,
                "free_margin":cfg.ACCOUNT_BALANCE,
            }
        info = mt5.account_info()
        if info is None:
            return None
        return {
            "balance":     info.balance,
            "equity":      info.equity,
            "margin":      info.margin,
            "free_margin": info.margin_free,
        }

    def _get_open_position_count(self):
        """Count open positions placed by this bridge."""
        if not MT5_AVAILABLE:
            return 0
        positions = mt5.positions_get()
        if positions is None:
            return 0
        return sum(1 for p in positions if p.magic == cfg.BRIDGE_ORDER_MAGIC)

    def _get_open_position_syms(self):
        """Get MT5 broker symbols of all open bridge positions."""
        if not MT5_AVAILABLE:
            return set()
        positions = mt5.positions_get()
        if positions is None:
            return set()
        return {p.symbol for p in positions if p.magic == cfg.BRIDGE_ORDER_MAGIC}

    def _get_todays_realized_pnl(self):
        """
        Sum of closed trade P&L for today from MT5 history.
        Only counts trades closed by this bridge (magic number).
        """
        if not MT5_AVAILABLE:
            return 0.0

        today_start = datetime.combine(
            date.today(), datetime.min.time()
        ).replace(tzinfo=timezone.utc)

        deals = mt5.history_deals_get(
            today_start,
            datetime.now(timezone.utc)
        )
        if deals is None:
            return 0.0

        total = 0.0
        for deal in deals:
            if deal.magic == cfg.BRIDGE_ORDER_MAGIC and deal.entry == mt5.DEAL_ENTRY_OUT:
                total += deal.profit + deal.commission + deal.swap
        return round(total, 2)

    # ── Daily reset ───────────────────────────────────────────

    def _check_daily_reset(self):
        """Reset daily P&L counter at midnight UTC."""
        today = date.today()
        if self._daily_date != today:
            if self._daily_date is not None:
                print(f"[RiskManager] 🔄 New trading day — resetting daily P&L (was ${self._daily_pnl:+,.2f})")
            self._daily_pnl   = 0.0
            self._trade_count = 0
            self._daily_date  = today
            # Only auto-clear halt if it was a daily-loss halt (not a drawdown halt)
            if self._halted and "daily" in self._halted_reason.lower():
                self._halted        = False
                self._halted_reason = ""
                print("[RiskManager] ✓ Daily loss halt cleared for new trading day")
            self._save_state()

    # ── Peak balance tracker ──────────────────────────────────

    def _update_peak(self, balance):
        """Update peak balance if current balance is higher."""
        if self._peak_balance is None or balance > self._peak_balance:
            self._peak_balance = balance
            self._save_state()

    # ── Core check ────────────────────────────────────────────

    def check(self, sym_motion):
        """
        Run all pre-trade checks for a given pair.
        Returns (allowed: bool, reason: str)
        Call this before every order placement.

        sym_motion: Motion symbol key e.g. "GBPJPY=X" or "XAU-USD"
        """
        with self._lock:
            self._check_daily_reset()

            # ── 1. Global halt ────────────────────────────────
            if self._halted:
                return False, f"TRADING HALTED — {self._halted_reason}"

            # ── 2. Fetch live account data ────────────────────
            acct = self._get_account_info()
            if acct is None:
                return False, "Cannot read MT5 account info — skipping order"

            balance = acct["balance"]
            self._update_peak(balance)

            # ── 3. Total drawdown check ───────────────────────
            drawdown = self._peak_balance - balance
            if drawdown >= cfg.MAX_TOTAL_DRAWDOWN:
                self._halted        = True
                self._halted_reason = (
                    f"Max drawdown breached — dropped ${drawdown:,.2f} from peak "
                    f"${self._peak_balance:,.2f} (limit: ${cfg.MAX_TOTAL_DRAWDOWN:,})"
                )
                self._save_state()
                self._alert_drawdown(drawdown)
                return False, self._halted_reason

            # Warn at 80% of drawdown limit
            warn_threshold = cfg.MAX_TOTAL_DRAWDOWN * 0.80
            if drawdown >= warn_threshold:
                print(f"[RiskManager] ⚠ DRAWDOWN WARNING — ${drawdown:,.2f} of ${cfg.MAX_TOTAL_DRAWDOWN:,} limit ({drawdown/cfg.MAX_TOTAL_DRAWDOWN*100:.1f}%)")

            # ── 4. Daily loss check ───────────────────────────
            # Refresh from MT5 history for accuracy
            realized_today = self._get_todays_realized_pnl()
            self._daily_pnl = realized_today

            if realized_today <= -cfg.MAX_DAILY_LOSS:
                self._halted        = True
                self._halted_reason = (
                    f"Daily loss limit hit — lost ${abs(realized_today):,.2f} today "
                    f"(limit: ${cfg.MAX_DAILY_LOSS:,}). Resumes tomorrow."
                )
                self._save_state()
                self._alert_daily_loss(realized_today)
                return False, self._halted_reason

            # Warn at 75% of daily loss limit
            if realized_today <= -(cfg.MAX_DAILY_LOSS * 0.75):
                print(f"[RiskManager] ⚠ DAILY LOSS WARNING — ${abs(realized_today):,.2f} of ${cfg.MAX_DAILY_LOSS:,} limit")

            # ── 5. Concurrent positions check ─────────────────
            open_count = self._get_open_position_count()
            if open_count >= cfg.MAX_CONCURRENT_TRADES:
                return False, f"Max concurrent trades reached ({open_count}/{cfg.MAX_CONCURRENT_TRADES})"

            # ── 6. Duplicate pair check ───────────────────────
            broker_sym    = cfg.MT5_SYMBOL_MAP.get(sym_motion, sym_motion.replace("=X","").replace("-",""))
            open_syms     = self._get_open_position_syms()
            if broker_sym in open_syms:
                return False, f"Already have an open position on {broker_sym} — skipping"

            # ── 7. Daily trade count check ────────────────────
            if self._trade_count >= cfg.MAX_DAILY_TRADES:
                return False, f"Max daily trades reached ({self._trade_count}/{cfg.MAX_DAILY_TRADES})"

            # ── All checks passed ─────────────────────────────
            return True, "OK"

    def record_trade_placed(self):
        """Call this after every successful order placement."""
        with self._lock:
            self._trade_count += 1
            self._save_state()

    # ── Status snapshot ───────────────────────────────────────

    def status(self):
        """Return current risk state as a dict — for dashboard display."""
        with self._lock:
            self._check_daily_reset()
            acct = self._get_account_info()
            balance  = acct["balance"] if acct else 0
            drawdown = (self._peak_balance - balance) if self._peak_balance else 0

            return {
                "halted":          self._halted,
                "halted_reason":   self._halted_reason,
                "balance":         round(balance, 2),
                "peak_balance":    round(self._peak_balance, 2) if self._peak_balance else 0,
                "drawdown":        round(drawdown, 2),
                "drawdown_limit":  cfg.MAX_TOTAL_DRAWDOWN,
                "drawdown_pct":    round(drawdown / cfg.MAX_TOTAL_DRAWDOWN * 100, 1) if cfg.MAX_TOTAL_DRAWDOWN else 0,
                "daily_pnl":       round(self._daily_pnl, 2),
                "daily_loss_limit":cfg.MAX_DAILY_LOSS,
                "daily_pnl_pct":   round(abs(self._daily_pnl) / cfg.MAX_DAILY_LOSS * 100, 1) if self._daily_pnl < 0 else 0,
                "trade_count":     self._trade_count,
                "max_daily_trades":cfg.MAX_DAILY_TRADES,
                "open_positions":  self._get_open_position_count(),
                "max_positions":   cfg.MAX_CONCURRENT_TRADES,
                "risk_per_trade":  cfg.RISK_PER_TRADE,
                "profit_target":   cfg.PROFIT_TARGET,
                "profit_hit":      (balance - cfg.ACCOUNT_BALANCE) >= cfg.PROFIT_TARGET if acct else False,
            }

    def reset_halt(self):
        """Manually clear a halt — use with caution."""
        with self._lock:
            self._halted        = False
            self._halted_reason = ""
            self._save_state()
        print("[RiskManager] ✓ Halt manually cleared")

    # ── Alerts ────────────────────────────────────────────────

    def _alert_drawdown(self, drawdown):
        print(f"\n{'='*60}")
        print(f"  🚨 DRAWDOWN LIMIT BREACHED")
        print(f"  Dropped: ${drawdown:,.2f}")
        print(f"  Peak:    ${self._peak_balance:,.2f}")
        print(f"  Limit:   ${cfg.MAX_TOTAL_DRAWDOWN:,}")
        print(f"  ALL TRADING HALTED")
        print(f"{'='*60}\n")

    def _alert_daily_loss(self, pnl):
        print(f"\n{'='*60}")
        print(f"  ⛔ DAILY LOSS LIMIT HIT")
        print(f"  Today's P&L: ${pnl:,.2f}")
        print(f"  Limit:       -${cfg.MAX_DAILY_LOSS:,}")
        print(f"  No new trades until tomorrow (midnight UTC)")
        print(f"{'='*60}\n")
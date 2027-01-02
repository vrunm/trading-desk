"""Index list, per-index assumptions and Yahoo Finance prices."""
from datetime import datetime, timezone
from typing import NamedTuple

import streamlit as st
import yfinance as yf

AS_OF = "December 2026"


class Index(NamedTuple):
    symbol: str
    region: str        # Americas, EMEA or APAC
    close_utc: float   # usual close, hours UTC (daylight saving ignored)
    multiplier: float  # proxy contract: USD per index point (the native currency is ignored)
    listed: bool       # True: the size copies a listed micro future; False: made up for this desk
    rate: float        # short-term interest rate, approximate
    dividend: float    # dividend yield, approximate; 0 for total-return indices
    spread_bps: float  # assumed base spread


# Only some rates, yields and multipliers were checked (see README). The rest are rough assumptions.
# Margins are one assumed pair for every index.
INITIAL_MARGIN, MAINTENANCE_MARGIN = 0.08, 0.06

METADATA = {
    "S&P 500": Index("^GSPC", "Americas", 21.0, 5.0, True, 0.0425, 0.011, 1),
    "Dow Jones": Index("^DJI", "Americas", 21.0, 0.5, True, 0.0425, 0.015, 1),
    "Nasdaq Composite": Index("^IXIC", "Americas", 21.0, 2.0, False, 0.0425, 0.007, 1),
    "NYSE Composite": Index("^NYA", "Americas", 21.0, 1.0, False, 0.0425, 0.018, 3),
    "Russell 2000": Index("^RUT", "Americas", 21.0, 5.0, True, 0.0425, 0.012, 2),
    "TSX Composite (Canada)": Index("^GSPTSE", "Americas", 21.0, 1.0, False, 0.0275, 0.026, 3),
    "Bovespa (Brazil)": Index("^BVSP", "Americas", 21.0, 1.0, False, 0.12, 0.0, 5),
    "FTSE 100 (UK)": Index("^FTSE", "EMEA", 16.5, 1.0, False, 0.04, 0.034, 2),
    "DAX (Germany)": Index("^GDAXI", "EMEA", 16.5, 1.0, True, 0.0275, 0.0, 1),
    "CAC 40 (France)": Index("^FCHI", "EMEA", 16.5, 1.0, False, 0.0275, 0.03, 2),
    "Euro Stoxx 50": Index("^STOXX50E", "EMEA", 16.5, 1.0, False, 0.0275, 0.028, 1),
    "SMI (Switzerland)": Index("^SSMI", "EMEA", 16.5, 1.0, False, 0.0025, 0.03, 3),
    "BSE Sensex (India)": Index("^BSESN", "APAC", 10.0, 1.0, False, 0.06, 0.012, 4),
    "Nifty 50 (India)": Index("^NSEI", "APAC", 10.0, 1.0, False, 0.06, 0.013, 3),
    "STI (Singapore)": Index("^STI", "APAC", 9.0, 1.0, False, 0.02, 0.045, 4),
    "Nikkei 225 (Japan)": Index("^N225", "APAC", 6.5, 1.0, False, 0.015, 0.021, 2),
    "Hang Seng (Hong Kong)": Index("^HSI", "APAC", 8.0, 1.0, False, 0.045, 0.033, 3),
    "Shanghai Composite": Index("000001.SS", "APAC", 7.0, 1.0, False, 0.0125, 0.025, 4),
    "KOSPI (South Korea)": Index("^KS11", "APAC", 6.5, 1.0, False, 0.0275, 0.017, 3),
    "ASX 200 (Australia)": Index("^AXJO", "APAC", 6.0, 1.0, False, 0.04, 0.041, 3),
    "TAIEX (Taiwan)": Index("^TWII", "APAC", 5.5, 1.0, False, 0.02, 0.028, 3),
}
INDICES = {name: meta.symbol for name, meta in METADATA.items()}
BY_SYMBOL = {meta.symbol: meta for meta in METADATA.values()}


@st.cache_data(ttl=60, show_spinner="Loading prices...")
def fetch_prices(symbol):
    """Five years of daily candles from Yahoo Finance (no key). Raises when nothing comes back."""
    data = yf.Ticker(symbol).history(period="5y", auto_adjust=True, timeout=15)
    if data.empty:
        raise ValueError("no price history came back")
    data = data.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
    data = data.dropna(subset=["open", "high", "low", "close"]).fillna({"volume": 0})
    # Yahoo sometimes repeats the latest day; the candle chart needs one row per date.
    return data[~data.index.normalize().duplicated(keep="last")]


@st.cache_data(ttl=60, show_spinner=False)
def fetch_quotes(symbols):
    """symbol -> (last level, % change on the previous day). A symbol with no data is left out."""
    closes = yf.download(list(symbols), period="10d", auto_adjust=True, progress=False, timeout=15)["Close"]
    quotes = {}
    for symbol in closes:
        series = closes[symbol].dropna()
        if len(series) > 1:
            quotes[symbol] = (float(series.iloc[-1]), float(series.iloc[-1] / series.iloc[-2] - 1) * 100)
    if not quotes:  # raising keeps the failure out of the cache
        raise ValueError("no quotes came back")
    return quotes


def completed(data, now=None):
    """Candles without today's (exchange date), which may still be forming."""
    exchange = data.index.tz or timezone.utc
    today = (now or datetime.now(timezone.utc)).astimezone(exchange).date()
    return data[data.index.date < today]


def completed_closes(data, now=None):
    return completed(data, now)["close"]


def day_open(data, now=None):
    """The open used to value holdings at the start of the UTC day, for the daily loss limit.

    With no candle dated today (weekend, holiday, before the open) the market has not moved today,
    so the latest price is the baseline, not an earlier day's open. Yahoo sometimes reports an open
    of zero, which would value holdings at nothing, so the previous close stands in.
    """
    today = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    if data.index[-1].date() != today:
        return float(data["close"].iloc[-1])
    opened = float(data["open"].iloc[-1])
    return opened if opened > 0 else float(data["close"].iloc[-2])

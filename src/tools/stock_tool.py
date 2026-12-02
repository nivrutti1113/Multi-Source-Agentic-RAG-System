"""Real-time stock quote and financial snapshot tool powered by yfinance."""

from __future__ import annotations

import yfinance as yf
from langchain_core.tools import tool
from pydantic import BaseModel, Field


class StockPriceInput(BaseModel):
    ticker: str = Field(
        ...,
        description="Stock ticker symbol, e.g. 'NVDA', 'AAPL', 'MSFT', 'GOOGL', or 'RELIANCE.NS'.",
    )


@tool("stock_price", args_schema=StockPriceInput)
def stock_price(ticker: str) -> str:
    """Fetch current or latest market price, daily change, market cap, and valuation metrics for a stock ticker."""
    symbol = ticker.strip().upper()
    if not symbol:
        return "Please provide a valid stock ticker symbol."

    try:
        stock = yf.Ticker(symbol)
        fast_info = getattr(stock, "fast_info", None)
        info = {}
        try:
            info = stock.info or {}
        except Exception:
            info = {}

        price = None
        prev_close = None
        currency = "USD"
        market_cap = None
        year_high = None
        year_low = None

        if fast_info is not None:
            price = getattr(fast_info, "last_price", None)
            prev_close = getattr(fast_info, "previous_close", None)
            currency = getattr(fast_info, "currency", None) or currency
            market_cap = getattr(fast_info, "market_cap", None)
            year_high = getattr(fast_info, "year_high", None)
            year_low = getattr(fast_info, "year_low", None)

        if price is None:
            price = info.get("currentPrice") or info.get("regularMarketPrice")
        if prev_close is None:
            prev_close = info.get("previousClose")
        if market_cap is None:
            market_cap = info.get("marketCap")

        if price is None:
            hist = stock.history(period="5d")
            if not hist.empty:
                price = float(hist["Close"].iloc[-1])
                if len(hist) >= 2:
                    prev_close = float(hist["Close"].iloc[-2])

        if price is None:
            return f"Could not retrieve price data for ticker '{symbol}'."

        name = info.get("shortName") or info.get("longName") or symbol
        sector = info.get("sector", "N/A")
        pe_ratio = info.get("trailingPE")

        change_str = "N/A"
        if prev_close and prev_close > 0:
            delta = price - prev_close
            pct = (delta / prev_close) * 100.0
            sign = "+" if delta >= 0 else ""
            change_str = f"{sign}{delta:.2f} ({sign}{pct:.2f}%)"

        mcap_str = (
            f"${market_cap / 1e9:.2f}B"
            if isinstance(market_cap, (int, float)) and market_cap > 0
            else "N/A"
        )
        range_str = (
            f"{year_low:.2f} - {year_high:.2f}"
            if isinstance(year_low, (int, float)) and isinstance(year_high, (int, float))
            else "N/A"
        )
        pe_str = f"{pe_ratio:.2f}" if isinstance(pe_ratio, (int, float)) else "N/A"

        return (
            f"Ticker: {symbol} ({name})\n"
            f"Latest Price: {price:.2f} {currency}\n"
            f"Daily Change: {change_str}\n"
            f"Market Cap: {mcap_str}\n"
            f"52-Week Range: {range_str}\n"
            f"Trailing P/E: {pe_str}\n"
            f"Sector: {sector}"
        )
    except Exception as exc:
        return f"Failed to fetch stock data for '{symbol}': {exc}"

import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime

# Establish connection to MetaTrader 5
if not mt5.initialize():
    print("initialize() failed, error code =", mt5.last_error())
    quit()

print("MetaTrader5 connection established successfully!")

symbols = ["XAUUSDc", "BTCUSDc"]

# Enable market data for the symbols
for symbol in symbols:
    if not mt5.symbol_select(symbol, True):
        print(f"Failed to select {symbol}, error code =", mt5.last_error())
        mt5.shutdown()
        quit()

# Get latest tick data for XAUUSDc
xauusd_tick = mt5.symbol_info_tick("XAUUSDc")
if xauusd_tick:
    print("\nLatest tick for XAUUSDc:")
    print(xauusd_tick)
else:
    print("\nFailed to get tick for XAUUSDc, error code =", mt5.last_error())

# Get latest tick data for BTCUSDc
btcusd_tick = mt5.symbol_info_tick("BTCUSDc")
if btcusd_tick:
    print("\nLatest tick for BTCUSDc:")
    print(btcusd_tick)
else:
    print("\nFailed to get tick for BTCUSDc, error code =", mt5.last_error())

def get_historical_data(symbol, timeframe, count):
    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, count)
    if rates is None:
        print(f"Failed to get historical data for {symbol}, error code =", mt5.last_error())
        return None
    rates_frame = pd.DataFrame(rates)
    rates_frame['time'] = pd.to_datetime(rates_frame['time'], unit='s')
    return rates_frame

# Get historical data for XAUUSDc (e.g., last 100 1-minute bars)
print("\nHistorical data for XAUUSDc (M1, last 100 bars):")
xauusd_history = get_historical_data("XAUUSDc", mt5.TIMEFRAME_M1, 100)
if xauusd_history is not None:
    print(xauusd_history.head())

# Get historical data for BTCUSDc (e.g., last 100 1-minute bars)
print("\nHistorical data for BTCUSDc (M1, last 100 bars):")
btcusd_history = get_historical_data("BTCUSDc", mt5.TIMEFRAME_M1, 100)
if btcusd_history is not None:
    print(btcusd_history.head())

# Shutdown connection to MetaTrader 5
mt5.shutdown()
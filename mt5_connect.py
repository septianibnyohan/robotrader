import MetaTrader5 as mt5

# Establish connection to MetaTrader 5
if not mt5.initialize():
    print("initialize() failed, error code =", mt5.last_error())
else:
    print("MetaTrader5 connection established successfully!")
    # Display data about MetaTrader 5 terminal
    print(mt5.terminal_info())
    # Shutdown connection to MetaTrader 5
    mt5.shutdown()
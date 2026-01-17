import MetaTrader5 as mt5

def send_market_order(symbol, volume, order_type, price, sl=0.0, tp=0.0, deviation=20, magic=202300, comment="python script order"):
    """
    Sends a market order to MetaTrader 5.

    Args:
        symbol (str): The trading instrument symbol (e.g., "XAUUSDc").
        volume (float): The trade volume.
        order_type (int): The order type (e.g., mt5.ORDER_TYPE_BUY, mt5.ORDER_TYPE_SELL).
        price (float): The price at which the order is to be executed.
        sl (float): The stop loss level.
        tp (float): The take profit level.
        deviation (int): The maximum deviation from the requested price in points.
        magic (int): The Magic Number of the order.
        comment (str): A comment for the order.

    Returns:
        dict: The result of the order operation.
    """
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": volume,
        "type": order_type,
        "price": price,
        "deviation": deviation,
        "magic": magic,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
        "sl": sl,
        "tp": tp,
    }

    result = mt5.order_send(request)
    return result

def close_position(position, price, deviation=20, magic=202300, comment="python close"):
    """
    Properly closes an existing MT5 position.
    """
    close_type = (
        mt5.ORDER_TYPE_SELL
        if position.type == mt5.ORDER_TYPE_BUY
        else mt5.ORDER_TYPE_BUY
    )

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": position.symbol,
        "volume": position.volume,
        "type": close_type,
        "position": position.ticket,   # 🔥 REQUIRED
        "price": price,
        "deviation": deviation,
        "magic": magic,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    return mt5.order_send(request)

if __name__ == "__main__":
    if not mt5.initialize():
        print("initialize() failed, error code =", mt5.last_error())
        quit()

    # Example Usage (for testing purposes, on a demo account!)
    # You would typically get the current bid/ask prices before sending an order
    symbol = "XAUUSDc"
    volume = 0.01  # Minimum volume for XAUUSDc on most brokers

    # Get current prices for XAUUSDc
    symbol_info = mt5.symbol_info_tick(symbol)
    if symbol_info is None:
        print(f"Failed to get symbol info for {symbol}")
        mt5.shutdown()
        quit()

    buy_price = symbol_info.ask
    sell_price = symbol_info.bid

    print(f"Current BUY price for {symbol}: {buy_price}")
    print(f"Current SELL price for {symbol}: {sell_price}")

    # Send a BUY order (uncomment to test on demo account)
    # print(f"\nSending a BUY order for {symbol} at {buy_price}...")
    # buy_result = send_market_order(symbol, volume, mt5.ORDER_TYPE_BUY, buy_price)
    # print(buy_result)

    # Send a SELL order (uncomment to test on demo account)
    # print(f"\nSending a SELL order for {symbol} at {sell_price}...")
    # sell_result = send_market_order(symbol, volume, mt5.ORDER_TYPE_SELL, sell_price)
    # print(sell_result)

    mt5.shutdown()
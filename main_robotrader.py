from pickle import FALSE
import MetaTrader5 as mt5
import time
from trade_module import send_market_order, close_position
from logging_module import setup_logging
import pandas as pd
import talib # Import TA-Lib
from datetime import datetime
from backtesting_framework import run_indicator_optimization
from mysql_params import (
    load_latest_params,
    load_last_backtest_date,
    save_last_backtest_date,
    seed_symbol_settings,
    load_symbol_settings,
    load_risk_state,
    save_risk_state,
)

# Setup logging
logger = setup_logging()

BACKTEST_LOOKBACK_DAYS = 1
DEFAULT_PARAMS = {
    "fast_ema": 15,
    "slow_ema": 30,
    "rsi_period": 10,
    "rsi_overbought": 70,
    "rsi_oversold": 20
}

last_ema = False
current_ema = False

# Define the indicator-based strategy function
def indicator_strategy(data, fast_ema_period, slow_ema_period, rsi_period, rsi_overbought, rsi_oversold):
    global last_ema, current_ema

    if len(data) < max(fast_ema_period, slow_ema_period, rsi_period):
        return 0 # No signal if not enough data

    data['fast_ema'] = talib.EMA(data['close'], timeperiod=fast_ema_period)
    data['slow_ema'] = talib.EMA(data['close'], timeperiod=slow_ema_period)
    data['rsi'] = talib.RSI(data['close'], timeperiod=rsi_period)

    print(f"fast_ema -1: {data['fast_ema'].iloc[-1]}")
    print(f"slow_ema -1: {data['slow_ema'].iloc[-1]}")
    print(f"fast_ema -2: {data['fast_ema'].iloc[-2]}")
    print(f"slow_ema -2: {data['slow_ema'].iloc[-2]}")
    print(f"rsi : {data['rsi'].iloc[-1]}")
    print(f"fast_ema -1 > slow_ema -1: {data['fast_ema'].iloc[-1] > data['slow_ema'].iloc[-1]}")
    print(f"fast_ema -2 <= slow_ema -2: {data['fast_ema'].iloc[-2] <= data['slow_ema'].iloc[-2]}")

    # Buy signal: fast EMA is above slow EMA, and RSI is not overbought
    #=data['fast_ema'].iloc[-2] <= data['slow_ema'].iloc[-2] and \
    # if data['fast_ema'].iloc[-1] > data['slow_ema'].iloc[-1] and data['rsi'].iloc[-1] < rsi_overbought:

    current_ema = data['fast_ema'].iloc[-1] > data['slow_ema'].iloc[-1]
    print(f"last_ema: {last_ema}, current_ema: {current_ema}")
    if last_ema and current_ema:
        last_ema = data['fast_ema'].iloc[-2] <= data['slow_ema'].iloc[-2]
        current_ema = data['fast_ema'].iloc[-1] > data['slow_ema'].iloc[-1]
        return 1

    if data['fast_ema'].iloc[-1] > data['slow_ema'].iloc[-1] and data['fast_ema'].iloc[-2] <= data['slow_ema'].iloc[-2] and data['rsi'].iloc[-1] < rsi_overbought:
        last_ema = data['fast_ema'].iloc[-2] <= data['slow_ema'].iloc[-2]
        current_ema = data['fast_ema'].iloc[-1] > data['slow_ema'].iloc[-1]
        return 1 # Buy
    # Sell signal: fast EMA is below slow EMA, and RSI is not oversold
    elif data['fast_ema'].iloc[-1] < data['slow_ema'].iloc[-1] and \
         data['rsi'].iloc[-1] > rsi_oversold:
        last_ema = data['fast_ema'].iloc[-2] <= data['slow_ema'].iloc[-2]
        current_ema = data['fast_ema'].iloc[-1] > data['slow_ema'].iloc[-1]
        return -1 # Sell/Close position
    
    last_ema = data['fast_ema'].iloc[-2] <= data['slow_ema'].iloc[-2]
    current_ema = data['fast_ema'].iloc[-1] > data['slow_ema'].iloc[-1]
    return 0 # Hold or no action


def load_best_params(symbol, timeframe):
    try:
        return load_latest_params(symbol, timeframe=timeframe)
    except Exception as exc:
        logger.error(f"[{symbol}] Failed to load best params from MySQL: {exc}")
        return None


def run_daily_backtest(symbol, timeframe):
    end_dt = datetime.now()
    start_dt = end_dt - pd.Timedelta(days=BACKTEST_LOOKBACK_DAYS)
    result = run_indicator_optimization(symbol, timeframe, start_dt, end_dt)
    if result and result.get("best_params"):
        merged = {**result["best_params"], **result.get("best_metrics", {})}
        logger.info(f"[{symbol}] Best params updated from daily backtest: {result['best_params']}")
        return merged
    logger.warning(f"[{symbol}] Daily backtest did not return best params. Using existing/default params.")
    return None

def main(trade_action_sleep_duration=900): # Default sleep duration after a trade action in seconds
    MAX_DAILY_LOSS_PCT = -3
    MAX_WEEKLY_LOSS_PCT = -7
    MAX_CONSECUTIVE_LOSSES = 5
    # --- MT5 Initialization with Retry Logic ---
    max_init_retries = 5
    init_retry_delay = 10 # seconds
    for i in range(max_init_retries):
        if mt5.initialize():
            logger.info("MetaTrader5 connection established successfully!")
            break
        else:
            logger.error(f"initialize() failed, error code = {mt5.last_error()}. Retrying in {init_retry_delay}s...")
            time.sleep(init_retry_delay)
    else:
        logger.error(f"Failed to initialize MetaTrader5 after {max_init_retries} attempts. Exiting.")
        return

    # symbols_to_trade = ["XAUUSDc", "BTCUSDc"] # Define multiple symbols
    symbols_to_trade = ["XAUUSDc"] # Define multiple symbols
    # symbols_to_trade = ["BTCUSDm"]

    default_symbol_settings = {
        "XAUUSDc": {"volume": 0.01, "sl_value": 2.4, "tp_value": 3, "is_percentage": False},
        # "BTCUSDc": {"volume": 0.01, "sl_value": 0.0004, "tp_value": 0.0008, "is_percentage": True} # Example: 0.1% SL, 0.2% TP
        "BTCUSDc": {"volume": 0.01, "sl_value": 480, "tp_value": 500, "is_percentage": False},
        "BTCUSDm": {"volume": 0.01, "sl_value": 40, "tp_value": 55, "is_percentage": False}
    }
    try:
        seed_symbol_settings(default_symbol_settings)
        symbol_settings = load_symbol_settings(symbols_to_trade) or {}
    except Exception as exc:
        logger.error(f"Failed to load symbol settings from MySQL: {exc}")
        symbol_settings = {}

    symbol_timeframes = {
        "BTCUSDm": mt5.TIMEFRAME_M5
    }

    trade_action_sleep_by_symbol = {
        "BTCUSDm": 60 * 16 * 5, # 16 minutes * timeframe 5
        "XAUUSDc": 60 * 1 * 1 # 3 minutes * timeframe 1
    }

    buy_sleep_by_symbol = {
        "BTCUSDm": 60 * 3 * 5,
        "XAUUSDc": 60 * 1 * 1
    }


    # Dictionary to keep track of order state (is_order, sl, tp) per symbol
    order_states = {symbol: {"is_order": False, "sl": 0, "tp": 0} for symbol in symbols_to_trade}
    consecutive_losses = {symbol: 0 for symbol in symbols_to_trade}

    account_info = mt5.account_info()
    current_day = datetime.now().date()
    current_week_year, current_week_num, _ = datetime.now().isocalendar()
    daily_start_balance = account_info.balance if account_info else None
    weekly_start_balance = account_info.balance if account_info else None
    try:
        global_risk_state = load_risk_state("global")
    except Exception as exc:
        logger.error(f"Failed to load global risk state from MySQL: {exc}")
        global_risk_state = None
    if global_risk_state:
        if global_risk_state.get("current_day") == current_day and global_risk_state.get("daily_start_balance") is not None:
            daily_start_balance = global_risk_state["daily_start_balance"]
        if global_risk_state.get("week_year") == current_week_year and global_risk_state.get("week_num") == current_week_num and global_risk_state.get("weekly_start_balance") is not None:
            weekly_start_balance = global_risk_state["weekly_start_balance"]
    try:
        save_risk_state(
            "global",
            current_day=current_day,
            week_year=current_week_year,
            week_num=current_week_num,
            daily_start_balance=daily_start_balance,
            weekly_start_balance=weekly_start_balance,
            consecutive_losses=0
        )
    except Exception as exc:
        logger.error(f"Failed to save global risk state to MySQL: {exc}")
    for symbol in symbols_to_trade:
        try:
            symbol_state = load_risk_state(f"symbol:{symbol}")
            if symbol_state:
                consecutive_losses[symbol] = symbol_state.get("consecutive_losses", 0)
        except Exception as exc:
            logger.error(f"[{symbol}] Failed to load risk state from MySQL: {exc}")

    logger.info(f"Monitoring multiple symbols with indicator-based strategy: {symbols_to_trade}...")

    try:
        last_backtest_date = load_last_backtest_date()
    except Exception as exc:
        logger.error(f"Failed to load backtest date from MySQL: {exc}")
        last_backtest_date = None
    best_params_cache = {
        symbol: load_best_params(symbol, symbol_timeframes.get(symbol, mt5.TIMEFRAME_M1))
        for symbol in symbols_to_trade
    }

    # Trading loop
    while True: # Run continuously for paper trading
        check_sleep_duration = 5 * 5 if any(s.upper() == "BTCUSDM" for s in symbols_to_trade) else 5
        time.sleep(check_sleep_duration) # Check every 5 seconds
        account_info = mt5.account_info()
        today = datetime.now().date()
        new_week_year, new_week_num, _ = datetime.now().isocalendar()
        if today != current_day:
            current_day = today
            if account_info:
                daily_start_balance = account_info.balance
            try:
                save_risk_state(
                    "global",
                    current_day=current_day,
                    week_year=new_week_year,
                    week_num=new_week_num,
                    daily_start_balance=daily_start_balance,
                    weekly_start_balance=weekly_start_balance,
                    consecutive_losses=0
                )
            except Exception as exc:
                logger.error(f"Failed to save daily risk state to MySQL: {exc}")
        if (new_week_year, new_week_num) != (current_week_year, current_week_num):
            current_week_year, current_week_num = new_week_year, new_week_num
            if account_info:
                weekly_start_balance = account_info.balance
            try:
                save_risk_state(
                    "global",
                    current_day=current_day,
                    week_year=current_week_year,
                    week_num=current_week_num,
                    daily_start_balance=daily_start_balance,
                    weekly_start_balance=weekly_start_balance,
                    consecutive_losses=0
                )
            except Exception as exc:
                logger.error(f"Failed to save weekly risk state to MySQL: {exc}")

        for symbol in symbols_to_trade:
                best_params_cache[symbol] = load_best_params(symbol, symbol_timeframes.get(symbol, mt5.TIMEFRAME_M1))

        for symbol in symbols_to_trade:
            # Define parameters for the indicator strategy from daily backtest
            symbol_params = best_params_cache.get(symbol) or DEFAULT_PARAMS
            
            fast_ema_period = symbol_params["fast_ema"]
            slow_ema_period = symbol_params["slow_ema"]
            rsi_period = symbol_params["rsi_period"]
            rsi_overbought = symbol_params["rsi_overbought"]
            rsi_oversold = symbol_params["rsi_oversold"]
            
            settings = symbol_settings.get(symbol)
            if not settings:
                logger.warning(f"No settings defined for symbol {symbol}. Skipping trading for this symbol.")
                continue

            # --- Data Retrieval with Retry Logic ---
            max_loop_data_retries = 3
            loop_data_retry_delay = 5 # seconds
            rates = None
            symbol_info = None

            for i in range(max_loop_data_retries):
                # Use a lookback period sufficient for all indicators (e.g., max of fast_ema, slow_ema, rsi_period)
                min_period_needed = max(fast_ema_period, slow_ema_period, rsi_period)
                timeframe = symbol_timeframes.get(symbol, mt5.TIMEFRAME_M1)
                rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, min_period_needed + 5)
                if rates is not None:
                    logger.info(f"[{symbol}] Historical data retrieved successfully in trading loop.")
                    break
                else:
                    logger.warning(f"[{symbol}] Failed to get historical data (error code = {mt5.last_error()}). Retrying in {loop_data_retry_delay}s...")
                    time.sleep(loop_data_retry_delay)
            else:
                logger.error(f"[{symbol}] Failed to get historical data after {max_loop_data_retries} attempts. Skipping trading cycle for this symbol.")
                continue

            for i in range(max_loop_data_retries):
                symbol_info = mt5.symbol_info_tick(symbol)
                if symbol_info is not None:
                    logger.info(f"[{symbol}] Symbol info retrieved successfully in trading loop.")
                    break
                else:
                    logger.warning(f"[{symbol}] Failed to get symbol info (error code = {mt5.last_error()}). Retrying in {loop_data_retry_delay}s...")
                    time.sleep(loop_data_retry_delay)
            else:
                logger.error(f"[{symbol}] Failed to get symbol info after {max_loop_data_retries} attempts. Skipping trading cycle for this symbol.")
                continue

            data_for_prediction = pd.DataFrame(rates)
            data_for_prediction['time'] = pd.to_datetime(data_for_prediction['time'], unit='s')
            data_for_prediction.set_index('time', inplace=True)

            current_ask = symbol_info.ask
            current_bid = symbol_info.bid
            current_last = current_bid
            
            print(f"current_last: {current_last}")

            # Retrieve order state for the current symbol
            current_order_state = order_states[symbol]
            print(f"current_order_state: {current_order_state}")

            # Custom Stop Loss / Take Profit check
            per_symbol_trade_sleep = trade_action_sleep_by_symbol.get(symbol, trade_action_sleep_duration)
            per_symbol_buy_sleep = buy_sleep_by_symbol.get(symbol, 180)

            if account_info and daily_start_balance and daily_start_balance > 0:
                daily_loss_pct = ((account_info.balance - daily_start_balance) / daily_start_balance) * 100
                if daily_loss_pct <= MAX_DAILY_LOSS_PCT:
                    logger.info(f"[{symbol}] Skipping trading because daily loss {daily_loss_pct:.2f}% <= {MAX_DAILY_LOSS_PCT}%")
                    continue

            if account_info and weekly_start_balance and weekly_start_balance > 0:
                weekly_loss_pct = ((account_info.balance - weekly_start_balance) / weekly_start_balance) * 100
                if weekly_loss_pct <= MAX_WEEKLY_LOSS_PCT:
                    logger.info(f"[{symbol}] Skipping trading because weekly loss {weekly_loss_pct:.2f}% <= {MAX_WEEKLY_LOSS_PCT}%")
                    continue

            if consecutive_losses.get(symbol, 0) >= MAX_CONSECUTIVE_LOSSES:
                logger.info(f"[{symbol}] Skipping trading because consecutive losses >= {MAX_CONSECUTIVE_LOSSES}")
                continue

            if current_order_state["is_order"]:
                logger.info(f"[{symbol}] current last: {current_last}, sl: {current_order_state['sl']:.4f}, tp: {current_order_state['tp']:.4f}")
                if current_last <= current_order_state["sl"]:
                    current_order_state["is_order"] = False
                    logger.info(f"[{symbol}] STOP LOSS triggered. Sleeping {per_symbol_trade_sleep} seconds.")
                    time.sleep(per_symbol_trade_sleep)
                    continue
                
                if current_last >= current_order_state["tp"]:
                    current_order_state["is_order"] = False
                    logger.info(f"[{symbol}] TAKE PROFIT triggered. Sleeping {per_symbol_trade_sleep} seconds.")
                    time.sleep(per_symbol_trade_sleep)
                    continue

            win_rate = symbol_params.get("win_rate")
            if win_rate is not None and win_rate < 60:
                logger.info(f"[{symbol}] Skipping trading because win_rate < 60 from backtest: {win_rate}")
                continue

            # --- Get Signal from Indicator Strategy ---
            signal = None
            try:
                signal = indicator_strategy(data_for_prediction.copy(), fast_ema_period, slow_ema_period, rsi_period, rsi_overbought, rsi_oversold)
                logger.info(f"[{symbol}] Current Bid: {current_bid}, Ask: {current_ask}. Indicator Strategy Signal: {signal}")
            except Exception as e:
                logger.error(f"[{symbol}] Error during indicator strategy signal generation: {e}. Skipping trade decision.")
                continue

            if signal is None:
                logger.warning(f"[{symbol}] Could not generate an indicator strategy signal. Skipping trade decision.")
                continue

            # --- Get Open Positions with Retry Logic ---
            max_positions_retries = 3
            positions_retry_delay = 5 # seconds
            open_positions = None

            for i in range(max_positions_retries):
                open_positions = mt5.positions_get(symbol=symbol)
                if open_positions is not None:
                    logger.info(f"[{symbol}] Open positions retrieved successfully.")
                    break
                else:
                    logger.warning(f"[{symbol}] Failed to get open positions (error code = {mt5.last_error()}). Retrying in {positions_retry_delay}s...")
                    time.sleep(positions_retry_delay)
            else:
                logger.error(f"[{symbol}] Failed to get open positions after {max_positions_retries} attempts. Skipping trade execution for this symbol.")
                continue

            # Ensure open_positions is an empty tuple if no positions are open
            if open_positions is None: # This can happen if positions_get returns an error/None
                open_positions = () # Treat as no open positions for safety

            # --- Live Trading Logic based on Indicator Strategy Signal with Error Handling ---
            try:
                if signal == 1 and not open_positions: # Buy signal and no open positions
                    logger.info(f"[{symbol}] Indicator Strategy predicts UP. BUY signal detected at {current_ask}")
                    
                    # Dynamic SL/TP calculation based on symbol settings
                    if settings["is_percentage"]:
                        sl_price = current_ask * (1 - settings["sl_value"])
                        tp_price = current_ask * (1 + settings["tp_value"])
                    else:
                        sl_price = current_ask - settings["sl_value"]
                        tp_price = current_ask + settings["tp_value"]

                    if current_order_state["is_order"]:
                        logger.info(f"[{symbol}] current last: {current_last}, sl: {current_order_state['sl']:.4f}, tp: {current_order_state['tp']:.4f}")
                        if current_last <= current_order_state["sl"]:
                            current_order_state["is_order"] = False
                            logger.info(f"[{symbol}] STOP LOSS triggered. Sleeping {per_symbol_trade_sleep} seconds.")
                            time.sleep(per_symbol_trade_sleep)
                            continue
                        
                        if current_last >= current_order_state["tp"]:
                            current_order_state["is_order"] = False
                            logger.info(f"[{symbol}] TAKE PROFIT triggered. Sleeping {per_symbol_trade_sleep} seconds.")
                            time.sleep(per_symbol_trade_sleep)
                            continue
                    else:
                        result = send_market_order(symbol, settings["volume"], mt5.ORDER_TYPE_BUY, current_ask, sl=sl_price, tp=tp_price)
                        print("f send market order -> current_ask: {current_ask}, sl_price: {sl_price}, tp_price: {tp_price}")
                        if result.retcode == mt5.TRADE_RETCODE_DONE:
                            logger.info(f"[{symbol}] BUY order placed successfully! Ticket: {result.order}")
                            current_order_state["is_order"] = True
                            current_order_state["sl"] = sl_price
                            current_order_state["tp"] = tp_price
                        else:
                            logger.error(f"[{symbol}] Failed to place BUY order: {result.comment}, Retcode: {result.retcode}")

                        logger.info(f"[{symbol}] Sleep {per_symbol_buy_sleep} seconds after buy position.")
                        time.sleep(per_symbol_buy_sleep)
                elif signal == -1 and open_positions: # Sell signal (close existing BUY positions)
                    logger.info(f"[{symbol}] Indicator Strategy predicts DOWN/SAME. SELL signal detected (closing existing position)")
                    for pos in open_positions:
                        if pos.type == mt5.ORDER_TYPE_BUY: # Only close BUY positions
                            result = close_position(position=pos, price=current_bid)
                            if result.retcode == mt5.TRADE_RETCODE_DONE:
                                logger.info(f"[{symbol}] Closed BUY position successfully! Ticket: {result.order}")
                                if current_bid <= pos.price_open:
                                    consecutive_losses[symbol] = consecutive_losses.get(symbol, 0) + 1
                                else:
                                    consecutive_losses[symbol] = 0
                                try:
                                    save_risk_state(
                                        f"symbol:{symbol}",
                                        consecutive_losses=consecutive_losses.get(symbol, 0)
                                    )
                                except Exception as exc:
                                    logger.error(f"[{symbol}] Failed to save risk state to MySQL: {exc}")
                            else:
                                logger.error(f"[{symbol}] Failed to close BUY position: {result.comment}, Retcode: {result.retcode}")
                            current_order_state["is_order"] = False
                            logger.info(f"[{symbol}] Sleep {per_symbol_trade_sleep} seconds after closing position.")
                            time.sleep(per_symbol_trade_sleep) # Pause after closing a position
                else:
                    logger.info(f"[{symbol}] No trading action taken based on ML prediction.")
            except Exception as e:
                logger.error(f"[{symbol}] Error during trade execution: {e}. Skipping to next symbol.")
                continue

    mt5.shutdown() # Only one shutdown call at the very end

if __name__ == "__main__":
    main() # Run main with default trade action sleep duration of 900 seconds
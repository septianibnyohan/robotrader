import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime
import talib # Import TA-Lib
import time
import logging
import os
from mysql_params import save_best_params, load_symbol_settings, save_symbol_settings

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("backtesting_log.log"),
        logging.StreamHandler()
    ]
)


def _ensure_backtest_file_handler():
    log_path = os.path.abspath("backtesting_log.log")
    logger = logging.getLogger()
    for handler in logger.handlers:
        if isinstance(handler, logging.FileHandler) and os.path.abspath(handler.baseFilename) == log_path:
            return
    file_handler = logging.FileHandler("backtesting_log.log")
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
    logger.addHandler(file_handler)


def _cleanup_backtest_log():
    log_path = os.path.abspath("backtesting_log.log")
    logger = logging.getLogger()
    for handler in list(logger.handlers):
        if isinstance(handler, logging.FileHandler) and os.path.abspath(handler.baseFilename) == log_path:
            handler.close()
            logger.removeHandler(handler)
    if os.path.exists(log_path):
        try:
            os.remove(log_path)
        except OSError as exc:
            logging.error(f"Failed to delete backtesting log: {exc}")

# Define the indicator-based strategy function outside the class
def indicator_strategy(data, fast_ema_period, slow_ema_period, rsi_period, rsi_overbought, rsi_oversold):
    # Ensure we have enough data for calculations
    if len(data) < max(fast_ema_period, slow_ema_period, rsi_period):
        return 0 # No signal if not enough data

    data['fast_ema'] = talib.EMA(data['close'], timeperiod=fast_ema_period)
    data['slow_ema'] = talib.EMA(data['close'], timeperiod=slow_ema_period)
    data['rsi'] = talib.RSI(data['close'], timeperiod=rsi_period)

    # Buy signal: fast EMA is above slow EMA, and RSI is not overbought
    if data['fast_ema'].iloc[-1] > data['slow_ema'].iloc[-1] and \
       data['fast_ema'].iloc[-2] <= data['slow_ema'].iloc[-2] and \
       data['rsi'].iloc[-1] < rsi_overbought:
        return 1 # Buy
    # Sell signal: fast EMA is below slow EMA, and RSI is not oversold
    elif data['fast_ema'].iloc[-1] < data['slow_ema'].iloc[-1] and \
         data['rsi'].iloc[-1] > rsi_oversold:
        return -1 # Sell/Close position
    
    return 0 # Hold or no action

class Backtester:
    def __init__(
        self,
        symbol,
        timeframe,
        start_date,
        end_date,
        initial_capital=10000.0,
        commission=0.0,
        spread=0.3,
        sl_value=None,
        tp_value=None,
        is_percentage=False
    ):
        self.symbol = symbol
        self.timeframe = timeframe
        self.start_date = start_date
        self.end_date = end_date
        self.data = None
        self.initial_capital = initial_capital
        self.capital = initial_capital
        self.commission = commission
        self.spread = spread
        self.point = 0.0 # Initialize point
        self.positions = 0
        self.trades = []
        self.sl_value = sl_value
        self.tp_value = tp_value
        self.is_percentage = is_percentage

    def load_historical_data(self):
        # Assuming mt5 is already initialized when this method is called.
        if not mt5.symbol_select(self.symbol, True):
            logging.error(f"Failed to select {self.symbol}, error code = {mt5.last_error()}")
            return False
        else:
            logging.info(f"Successfully selected {self.symbol}.")
            time.sleep(1) # Give MT5 time

        symbol_info = mt5.symbol_info(self.symbol)
        if symbol_info:
            logging.info(f"Symbol Info for {self.symbol}: {symbol_info}")
            self.point = symbol_info.point # Store the point value
            time.sleep(1) # Give MT5 time
        else:
            logging.error(f"Failed to get symbol info for {self.symbol}, error code = {mt5.last_error()}")
            time.sleep(1) # Give MT5 time

        logging.info(f"Requesting historical data for symbol: {self.symbol}, timeframe: {self.timeframe}, from: {self.start_date}, to: {self.end_date}")
        rates = mt5.copy_rates_range(self.symbol, self.timeframe, self.start_date, self.end_date)
        logging.info(f"mt5.copy_rates_range error code: {mt5.last_error()}") # Explicit error check

        if rates is None:
            logging.error(f"Failed to get historical data for {self.symbol}, error code = {mt5.last_error()}")
            return False

        self.data = pd.DataFrame(rates)
        self.data['time'] = pd.to_datetime(self.data['time'], unit='s')
        self.data.set_index('time', inplace=True)
        logging.info(f"Loaded {len(self.data)} bars for {self.symbol} from {self.start_date} to {self.end_date})")
        return True

    def run_strategy(
        self,
        strategy_function,
        fast_ema_period,
        slow_ema_period,
        rsi_period,
        rsi_overbought,
        rsi_oversold,
        min_period_needed,
        sl_value=None,
        tp_value=None,
        is_percentage=False
    ):
        if self.data is None:
            logging.error("Historical data not loaded. Please call load_historical_data() first.")
            return
        
        logging.info(f"Running indicator strategy for {self.symbol}...")
        
        # Initialize capital, positions, and trades for this backtest run
        self.capital = self.initial_capital
        self.positions = 0
        self.trades = []
        open_price = None
        sl_price = None
        tp_price = None

        # We need enough data for the indicators to be calculated
        start_index = min_period_needed

        if start_index >= len(self.data):
            logging.warning(f"Not enough historical data for indicator strategy (min_period_needed: {min_period_needed}).")
            return

        for i in range(start_index, len(self.data)):
            current_time = self.data.index[i]
            current_close = self.data['close'].iloc[i]
            current_high = self.data['high'].iloc[i]
            current_low = self.data['low'].iloc[i]

            if self.positions > 0 and sl_price is not None and tp_price is not None:
                sl_hit = current_low <= sl_price
                tp_hit = current_high >= tp_price
                if sl_hit or tp_hit:
                    exit_price = sl_price if sl_hit else tp_price
                    proceeds = self.positions * exit_price * (1 - self.commission)
                    self.capital += proceeds
                    reason = "SL" if sl_hit else "TP"
                    self.trades.append({
                        'time': current_time,
                        'type': 'SELL',
                        'price': exit_price,
                        'volume': self.positions,
                        'capital': self.capital,
                        'reason': reason
                    })
                    logging.info(f"{reason} hit at {exit_price:.5f} on {current_time}. Capital: {self.capital:.2f}")
                    self.positions = 0
                    open_price = None
                    sl_price = None
                    tp_price = None
                    continue

            # Get signal from the strategy function
            # Pass only data up to the current point for realistic backtesting
            signal = strategy_function(self.data.iloc[:i+1].copy(), fast_ema_period, slow_ema_period, rsi_period, rsi_overbought, rsi_oversold)

            # Simulate trades
            if signal == 1 and self.positions == 0:  # Buy signal and no open positions
                volume_to_trade = 0.01 # Example fixed volume for backtesting
                self.positions = volume_to_trade # Representing volume as number of units

                # Calculate buy price with spread
                buy_price = current_close + (self.spread * self.point)
                cost = volume_to_trade * buy_price * (1 + self.commission)

                if self.capital >= cost: # Ensure enough capital
                    self.capital -= cost
                    self.trades.append({'time': current_time, 'type': 'BUY', 'price': buy_price, 'volume': volume_to_trade, 'capital': self.capital})
                    logging.info(f"BUY at {buy_price:.5f} (close: {current_close:.5f}, spread: {self.spread} pips) on {current_time}. Capital: {self.capital:.2f}")
                    open_price = buy_price
                    if sl_value is not None and tp_value is not None:
                        if is_percentage:
                            sl_price = open_price * (1 - sl_value)
                            tp_price = open_price * (1 + tp_value)
                        else:
                            sl_price = open_price - sl_value
                            tp_price = open_price + tp_value
                else:
                    logging.warning(f"Insufficient capital to BUY at {buy_price:.5f} on {current_time}. Capital: {self.capital:.2f}")
                    self.positions = 0 # No position opened

            elif signal == -1 and self.positions > 0: # Sell signal or close position
                # Calculate sell price with spread
                sell_price = current_close - (self.spread * self.point)
                proceeds = self.positions * sell_price * (1 - self.commission)
                self.capital += proceeds
                self.trades.append({'time': current_time, 'type': 'SELL', 'price': sell_price, 'volume': self.positions, 'capital': self.capital})
                logging.info(f"SELL (close) at {sell_price:.5f} (close: {current_close:.5f}, spread: {self.spread} pips) on {current_time}. Capital: {self.capital:.2f}")
                self.positions = 0
                open_price = None
                sl_price = None
                tp_price = None

        # If there's an open position at the end, close it
        if self.positions > 0:
            final_close = self.data['close'].iloc[-1]
            final_sell_price = final_close - (self.spread * self.point)
            self.capital += self.positions * final_sell_price * (1 - self.commission)
            self.trades.append({'time': self.data.index[-1], 'type': 'CLOSE', 'price': final_sell_price, 'volume': self.positions, 'capital': self.capital})
            self.positions = 0
            logging.info(f"Closing open position at {final_sell_price:.5f} on {self.data.index[-1]}. Final Capital: {self.capital:.2f}")

        logging.info(f"\nBacktesting finished for {self.symbol}. Final Capital: {self.capital:.2f}")
        return pd.DataFrame(self.trades)

    def analyze_results(self, trade_log):
        if trade_log.empty:
            logging.info("\nNo trades to analyze.")
            return {}

        net_profit = self.capital - self.initial_capital

        trade_profits = []
        for i in range(1, len(trade_log)):
            if trade_log['type'].iloc[i] == 'SELL' or trade_log['type'].iloc[i] == 'CLOSE':
                if i > 0 and trade_log['type'].iloc[i-1] == 'BUY':
                    buy_trade = trade_log.iloc[i-1]
                    sell_trade = trade_log.iloc[i]
                    profit = (sell_trade['price'] * sell_trade['volume'] * (1 - self.commission)) - \
                             (buy_trade['price'] * buy_trade['volume'] * (1 + self.commission))
                    trade_profits.append(profit)

        if not trade_profits:
            return {
                'net_profit': net_profit,
                'total_trades': 0,
                'winning_trades': 0,
                'losing_trades': 0,
                'win_rate': 0,
                'gross_profit': 0,
                'gross_loss': 0,
                'profit_factor': 0,
                'max_drawdown': 0
            }

        total_trades = len(trade_profits)
        winning_trades = sum(1 for p in trade_profits if p > 0)
        losing_trades = sum(1 for p in trade_profits if p < 0)
        gross_profit = sum(p for p in trade_profits if p > 0)
        gross_loss = sum(p for p in trade_profits if p < 0)

        win_rate = (winning_trades / total_trades) * 100 if total_trades > 0 else 0
        profit_factor = abs(gross_profit / gross_loss) if gross_loss != 0 else float('inf')

        max_drawdown = 0.0
        peak = self.initial_capital
        for trade_idx in range(len(trade_log)):
            current_equity = trade_log['capital'].iloc[trade_idx]
            if current_equity > peak:
                peak = current_equity
            drawdown = (peak - current_equity) / peak
            if drawdown > max_drawdown: # Keep as raw decimal for now, convert to % for display
                max_drawdown = drawdown

        return {
            'net_profit': net_profit,
            'total_trades': total_trades,
            'winning_trades': winning_trades,
            'losing_trades': losing_trades,
            'win_rate': win_rate,
            'gross_profit': gross_profit,
            'gross_loss': gross_loss,
            'profit_factor': profit_factor,
            'max_drawdown': max_drawdown * 100  # Convert to percentage for consistency
        }

    def optimize_parameters(
        self,
        fast_ema_range,
        slow_ema_range,
        rsi_period_range,
        rsi_overbought_range,
        rsi_oversold_range,
        sl_values,
        tp_values,
        is_percentage
    ):
        best_profit = -float('inf')
        best_params = {}
        optimization_results = []

        original_data = self.data.copy() # Keep original data for multiple backtests

        logging.info("\n--- Running Indicator-Based Strategy Optimization ---")
        for fast_ema_p in fast_ema_range:
            for slow_ema_p in slow_ema_range:
                if fast_ema_p >= slow_ema_p: # Skip invalid combinations
                    continue
                for rsi_p in rsi_period_range:
                    for rsi_ob in rsi_overbought_range:
                        for rsi_os in rsi_oversold_range:
                            if rsi_os >= rsi_ob: # Skip invalid combinations
                                continue
                            for sl_value in sl_values:
                                for tp_value in tp_values:
                                    logging.info(f"Testing Fast EMA: {fast_ema_p}, Slow EMA: {slow_ema_p}, RSI Period: {rsi_p}, Overbought: {rsi_ob}, Oversold: {rsi_os}, SL: {sl_value}, TP: {tp_value}...")

                                    # Reset backtester state for each run
                                    self.capital = self.initial_capital
                                    self.positions = 0
                                    self.trades = []
                                    self.data = original_data.copy() # Use a fresh copy of data

                                    min_period_needed = max(fast_ema_p, slow_ema_p, rsi_p)
                                    if min_period_needed >= len(self.data):
                                        logging.warning(f"Skipping due to insufficient data for current parameters. Min period needed: {min_period_needed}, Data length: {len(self.data)}")
                                        continue
                                    
                                    trade_log = self.run_strategy(
                                        indicator_strategy,
                                        fast_ema_p,
                                        slow_ema_p,
                                        rsi_p,
                                        rsi_ob,
                                        rsi_os,
                                        min_period_needed,
                                        sl_value=sl_value,
                                        tp_value=tp_value,
                                        is_percentage=is_percentage
                                    )
                                    results = self.analyze_results(trade_log)

                                    if results and results['net_profit'] > best_profit:
                                        best_profit = results['net_profit']
                                        best_params = {
                                            'fast_ema': fast_ema_p,
                                            'slow_ema': slow_ema_p,
                                            'rsi_period': rsi_p,
                                            'rsi_overbought': rsi_ob,
                                            'rsi_oversold': rsi_os,
                                            'sl_value': sl_value,
                                            'tp_value': tp_value,
                                            'is_percentage': is_percentage
                                        }

                                    optimization_results.append({
                                        'fast_ema': fast_ema_p,
                                        'slow_ema': slow_ema_p,
                                        'rsi_period': rsi_p,
                                        'rsi_overbought': rsi_ob,
                                        'rsi_oversold': rsi_os,
                                        'sl_value': sl_value,
                                        'tp_value': tp_value,
                                        'net_profit': results['net_profit'] if results else 0,
                                        'total_trades': results['total_trades'] if results else 0,
                                        'profit_factor': results['profit_factor'] if results else 0,
                                        'win_rate': results['win_rate'] if results else 0,
                                        'max_drawdown': results['max_drawdown'] if results else 0
                                    })
        logging.info("\n--- Indicator-Based Strategy Optimization Complete ---")
        if best_params:
            logging.info(f"Best Parameters: Fast EMA={best_params['fast_ema']}, Slow EMA={best_params['slow_ema']}, RSI Period={best_params['rsi_period']}, Overbought={best_params['rsi_overbought']}, Oversold={best_params['rsi_oversold']}")
            logging.info(f"Recommended SL/TP: SL={best_params['sl_value']}, TP={best_params['tp_value']}, Percent={best_params['is_percentage']}")
            logging.info(f"Highest Net Profit: {best_profit:.2f}")
        else:
            logging.info("No profitable parameters found.")

        return pd.DataFrame(optimization_results)


def run_indicator_optimization(symbol, timeframe, start_dt, end_dt, ranges=None):
    if symbol.upper().startswith("BTCUSDm"):
        timeframe = mt5.TIMEFRAME_M5
    optimization_start = datetime.now()
    _ensure_backtest_file_handler()
    try:
        sl_value = None
        tp_value = None
        is_percentage = False
        symbol_settings = None
        try:
            settings = load_symbol_settings([symbol]) or {}
            symbol_settings = settings.get(symbol)
            if symbol_settings:
                sl_value = symbol_settings.get("sl_value")
                tp_value = symbol_settings.get("tp_value")
                is_percentage = bool(symbol_settings.get("is_percentage", False))
        except Exception as exc:
            logging.error(f"Failed to load symbol settings for backtest: {exc}")

        if ranges is None:
            ranges = {
                "fast_ema_periods": range(10, 30, 5),
                "slow_ema_periods": range(20, 80, 10),
                "rsi_periods": range(10, 20, 2),
                "rsi_overbought_levels": range(60, 85, 5),
                "rsi_oversold_levels": range(15, 30, 5),
                "sl_values": None,
                "tp_values": None
            }

        sl_values = ranges.get("sl_values")
        tp_values = ranges.get("tp_values")
        if not sl_values:
            if sl_value is None:
                sl_values = [1.0]
            else:
                sl_values = sorted(set([round(sl_value * 0.5, 6), sl_value, round(sl_value * 1.5, 6)]))
        if not tp_values:
            if tp_value is None:
                tp_values = [1.0]
            else:
                tp_values = sorted(set([round(tp_value * 0.5, 6), tp_value, round(tp_value * 1.5, 6)]))

        backtester = Backtester(
            symbol,
            timeframe,
            start_dt,
            end_dt,
            sl_value=sl_value,
            tp_value=tp_value,
            is_percentage=is_percentage
        )
        if not backtester.load_historical_data():
            logging.error("Backtesting failed: could not load historical data.")
            return None

        results_df = backtester.optimize_parameters(
            ranges["fast_ema_periods"],
            ranges["slow_ema_periods"],
            ranges["rsi_periods"],
            ranges["rsi_overbought_levels"],
            ranges["rsi_oversold_levels"],
            sl_values,
            tp_values,
            is_percentage
        )
        optimization_end = datetime.now()

        if results_df.empty:
            logging.warning("Optimization produced no results.")
            return None

        best_row = results_df.sort_values(by=["net_profit", "win_rate"], ascending=[False, False]).iloc[0]
        best_params = {
            "fast_ema": int(best_row["fast_ema"]),
            "slow_ema": int(best_row["slow_ema"]),
            "rsi_period": int(best_row["rsi_period"]),
            "rsi_overbought": float(best_row["rsi_overbought"]),
            "rsi_oversold": float(best_row["rsi_oversold"])
        }
        best_metrics = {
            "net_profit": float(best_row["net_profit"]),
            "total_trades": int(best_row["total_trades"]),
            "profit_factor": float(best_row["profit_factor"]),
            "win_rate": float(best_row["win_rate"]),
            "max_drawdown": float(best_row["max_drawdown"]),
            "backtest_duration_seconds": (optimization_end - optimization_start).total_seconds()
        }

        payload = {
            "symbol": symbol,
            "timeframe": timeframe,
            "start_dt": start_dt.isoformat(),
            "end_dt": end_dt.isoformat(),
            "generated_at": datetime.now().isoformat(),
            "best_params": best_params,
            "best_metrics": best_metrics
        }

        try:
            save_best_params(payload)
            logging.info("Saved best parameters to MySQL.")
            if "sl_value" in best_row and "tp_value" in best_row:
                try:
                    save_symbol_settings(
                        symbol,
                        {
                            "volume": (symbol_settings or {}).get("volume", 0.01),
                            "sl_value": float(best_row["sl_value"]),
                            "tp_value": float(best_row["tp_value"]),
                            "is_percentage": is_percentage
                        }
                    )
                    logging.info("Updated symbol_settings with recommended SL/TP.")
                except Exception as exc:
                    logging.error(f"Failed to update symbol_settings with recommended SL/TP: {exc}")
        except Exception as exc:
            logging.error(f"Failed to save best parameters to MySQL: {exc}")

        return payload
    finally:
        _cleanup_backtest_log()


if __name__ == "__main__":
    while True:
        
        if not mt5.initialize():
            logging.error(f"MetaTrader5 initialization failed, error code = {mt5.last_error()}")
        else:
            logging.info("MetaTrader5 connection established successfully!")
            symbol_to_test = "XAUUSDc"
            # symbol_to_test = "BTCUSDm"
            timeframe_to_test = mt5.TIMEFRAME_M1
            end_dt = datetime.now()
            start_dt = end_dt - pd.Timedelta(days=5 if symbol_to_test.upper() == "BTCUSDM" else 1)

            result = run_indicator_optimization(symbol_to_test, timeframe_to_test, start_dt, end_dt)

            count = 60 * 5 if symbol_to_test.upper() == "BTCUSDM" else 60
            while count > 0:
                print(f"waiting for {count} minutes...")
                count = count - 1
                time.sleep(60)

            # backtester = Backtester(symbol_to_test, timeframe_to_test, start_dt, end_dt)

            # logging.info(f"DEBUG: Timeframe value before loading data: {timeframe_to_test}")

            # if backtester.load_historical_data():
            #     # Define ranges for indicator-based strategy parameter optimization
            #     fast_ema_periods = range(10, 30, 5)  # e.g., 10, 15, 20, 25
            #     slow_ema_periods = range(30, 80, 10) # e.g., 30, 40, 50, 60, 70
            #     rsi_periods = range(10, 20, 2)       # e.g., 10, 12, 14, 16, 18
            #     rsi_overbought_levels = range(70, 85, 5) # e.g., 70, 75, 80
            #     rsi_oversold_levels = range(15, 30, 5) # e.g., 15, 20, 25

            #     optimization_results_df = backtester.optimize_parameters(
            #         fast_ema_periods, slow_ema_periods, rsi_periods, rsi_overbought_levels, rsi_oversold_levels
            #     )

            #     logging.info("\nIndicator-Based Strategy Optimization Results Summary (Highest Profit):")
            #     # Filter for profitable strategies and sort by net_profit, then win_rate
            #     profitable_results = optimization_results_df[optimization_results_df['net_profit'] > 0]
            #     if not profitable_results.empty:
            #         best_strategy = profitable_results.sort_values(by=['net_profit', 'win_rate'], ascending=[False, False]).iloc[0]
            #         logging.info(best_strategy)
            #     else:
            #         logging.info("No profitable strategies found.")

            #     logging.info("\nBacktesting framework initialized and indicator strategy optimization run.")

            mt5.shutdown()
            logging.info("MetaTrader5 connection shut down.")

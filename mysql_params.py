import pymysql

DB_HOST = "localhost"
DB_USER = "root"
DB_PASSWORD = "septian"
DB_NAME = "robotrader"


def _connect(db_name=None):
    return pymysql.connect(
        host=DB_HOST,
        user=DB_USER,
        password=DB_PASSWORD,
        database=db_name,
        autocommit=True
    )


def _init_db():
    with _connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}`")
    with _connect(DB_NAME) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS best_params (
                    id BIGINT PRIMARY KEY AUTO_INCREMENT,
                    symbol VARCHAR(32) NOT NULL,
                    timeframe INT NOT NULL,
                    start_dt VARCHAR(32) NOT NULL,
                    end_dt VARCHAR(32) NOT NULL,
                    generated_at VARCHAR(32) NOT NULL,
                    fast_ema INT NOT NULL,
                    slow_ema INT NOT NULL,
                    rsi_period INT NOT NULL,
                    rsi_overbought DOUBLE NOT NULL,
                    rsi_oversold DOUBLE NOT NULL,
                    net_profit DOUBLE NOT NULL,
                    total_trades INT NOT NULL DEFAULT 0,
                    profit_factor DOUBLE NOT NULL,
                    win_rate DOUBLE NOT NULL,
                    max_drawdown DOUBLE NOT NULL,
                    backtest_duration_seconds DOUBLE NOT NULL DEFAULT 0
                )
                """
            )
            cursor.execute(
                """
                SELECT COUNT(*) 
                FROM information_schema.statistics
                WHERE table_schema = %s
                  AND table_name = 'best_params'
                  AND index_name = 'idx_best_params_symbol_time'
                """,
                (DB_NAME,)
            )
            index_exists = cursor.fetchone()[0] > 0
            if not index_exists:
                cursor.execute(
                    "CREATE INDEX idx_best_params_symbol_time ON best_params(symbol, generated_at)"
                )
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.columns
                WHERE table_schema = %s
                  AND table_name = 'best_params'
                  AND column_name = 'total_trades'
                """,
                (DB_NAME,)
            )
            total_trades_exists = cursor.fetchone()[0] > 0
            if not total_trades_exists:
                cursor.execute(
                    "ALTER TABLE best_params ADD COLUMN total_trades INT NOT NULL DEFAULT 0"
                )
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.columns
                WHERE table_schema = %s
                  AND table_name = 'best_params'
                  AND column_name = 'backtest_duration_seconds'
                """,
                (DB_NAME,)
            )
            duration_exists = cursor.fetchone()[0] > 0
            if not duration_exists:
                cursor.execute(
                    "ALTER TABLE best_params ADD COLUMN backtest_duration_seconds DOUBLE NOT NULL DEFAULT 0"
                )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS backtest_state (
                    key_name VARCHAR(64) PRIMARY KEY,
                    last_backtest_date DATE NOT NULL
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS symbol_settings (
                    symbol VARCHAR(32) PRIMARY KEY,
                    volume DOUBLE NOT NULL,
                    sl_value DOUBLE NOT NULL,
                    tp_value DOUBLE NOT NULL,
                    is_percentage TINYINT(1) NOT NULL,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                        ON UPDATE CURRENT_TIMESTAMP
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS risk_state (
                    key_name VARCHAR(64) PRIMARY KEY,
                    current_day DATE NULL,
                    week_year INT NULL,
                    week_num INT NULL,
                    daily_start_balance DOUBLE NULL,
                    weekly_start_balance DOUBLE NULL,
                    consecutive_losses INT NOT NULL DEFAULT 0,
                    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                        ON UPDATE CURRENT_TIMESTAMP
                )
                """
            )


def save_best_params(payload):
    _init_db()
    with _connect(DB_NAME) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO best_params (
                    symbol,
                    timeframe,
                    start_dt,
                    end_dt,
                    generated_at,
                    fast_ema,
                    slow_ema,
                    rsi_period,
                    rsi_overbought,
                    rsi_oversold,
                    net_profit,
                    total_trades,
                    profit_factor,
                    win_rate,
                    max_drawdown,
                    backtest_duration_seconds
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    payload["symbol"],
                    payload["timeframe"],
                    payload["start_dt"],
                    payload["end_dt"],
                    payload["generated_at"],
                    payload["best_params"]["fast_ema"],
                    payload["best_params"]["slow_ema"],
                    payload["best_params"]["rsi_period"],
                    payload["best_params"]["rsi_overbought"],
                    payload["best_params"]["rsi_oversold"],
                    payload["best_metrics"]["net_profit"],
                    payload["best_metrics"].get("total_trades", 0),
                    payload["best_metrics"]["profit_factor"],
                    payload["best_metrics"]["win_rate"],
                    payload["best_metrics"]["max_drawdown"],
                    payload["best_metrics"].get("backtest_duration_seconds", 0)
                )
            )


def load_latest_params(symbol, timeframe=None):
    _init_db()
    with _connect(DB_NAME) as conn:
        with conn.cursor() as cursor:
            if timeframe is None:
                cursor.execute(
                    """
                    SELECT fast_ema, slow_ema, rsi_period, rsi_overbought, rsi_oversold, net_profit, total_trades, win_rate
                    FROM best_params
                    WHERE symbol = %s
                    ORDER BY generated_at DESC
                    LIMIT 1
                    """,
                    (symbol,)
                )
            else:
                cursor.execute(
                    """
                    SELECT fast_ema, slow_ema, rsi_period, rsi_overbought, rsi_oversold, net_profit, total_trades, win_rate
                    FROM best_params
                    WHERE symbol = %s AND timeframe = %s
                    ORDER BY generated_at DESC
                    LIMIT 1
                    """,
                    (symbol, timeframe)
                )
            row = cursor.fetchone()
            if not row:
                return None
            return {
                "fast_ema": int(row[0]),
                "slow_ema": int(row[1]),
                "rsi_period": int(row[2]),
                "rsi_overbought": float(row[3]),
                "rsi_oversold": float(row[4]),
                "net_profit": float(row[5]),
                "total_trades": int(row[6]) if len(row) > 6 and row[6] is not None else 0,
                "win_rate": float(row[7]) if len(row) > 7 and row[7] is not None else 0.0
            }


def load_last_backtest_date(key_name="global"):
    _init_db()
    with _connect(DB_NAME) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT last_backtest_date
                FROM backtest_state
                WHERE key_name = %s
                """,
                (key_name,)
            )
            row = cursor.fetchone()
            if not row:
                return None
            return row[0]


def save_last_backtest_date(last_backtest_date, key_name="global"):
    _init_db()
    with _connect(DB_NAME) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO backtest_state (key_name, last_backtest_date)
                VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE last_backtest_date = VALUES(last_backtest_date)
                """,
                (key_name, last_backtest_date)
            )


def seed_symbol_settings(default_settings):
    _init_db()
    if not default_settings:
        return
    with _connect(DB_NAME) as conn:
        with conn.cursor() as cursor:
            for symbol, settings in default_settings.items():
                cursor.execute(
                    """
                    INSERT IGNORE INTO symbol_settings
                        (symbol, volume, sl_value, tp_value, is_percentage)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        symbol,
                        settings["volume"],
                        settings["sl_value"],
                        settings["tp_value"],
                        int(bool(settings["is_percentage"]))
                    )
                )


def load_symbol_settings(symbols=None):
    _init_db()
    with _connect(DB_NAME) as conn:
        with conn.cursor() as cursor:
            if symbols:
                placeholders = ", ".join(["%s"] * len(symbols))
                cursor.execute(
                    f"""
                    SELECT symbol, volume, sl_value, tp_value, is_percentage
                    FROM symbol_settings
                    WHERE symbol IN ({placeholders})
                    """,
                    tuple(symbols)
                )
            else:
                cursor.execute(
                    """
                    SELECT symbol, volume, sl_value, tp_value, is_percentage
                    FROM symbol_settings
                    """
                )
            rows = cursor.fetchall()
            return {
                row[0]: {
                    "volume": float(row[1]),
                    "sl_value": float(row[2]),
                    "tp_value": float(row[3]),
                    "is_percentage": bool(row[4])
                }
                for row in rows
            }


def save_symbol_settings(symbol, settings):
    _init_db()
    with _connect(DB_NAME) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO symbol_settings (symbol, volume, sl_value, tp_value, is_percentage)
                VALUES (%s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    volume = VALUES(volume),
                    sl_value = VALUES(sl_value),
                    tp_value = VALUES(tp_value),
                    is_percentage = VALUES(is_percentage)
                """,
                (
                    symbol,
                    settings["volume"],
                    settings["sl_value"],
                    settings["tp_value"],
                    int(bool(settings["is_percentage"]))
                )
            )


def load_risk_state(key_name):
    _init_db()
    with _connect(DB_NAME) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT key_name, current_day, week_year, week_num, daily_start_balance, weekly_start_balance, consecutive_losses
                FROM risk_state
                WHERE key_name = %s
                """,
                (key_name,)
            )
            row = cursor.fetchone()
            if not row:
                return None
            return {
                "key_name": row[0],
                "current_day": row[1],
                "week_year": row[2],
                "week_num": row[3],
                "daily_start_balance": row[4],
                "weekly_start_balance": row[5],
                "consecutive_losses": int(row[6]) if row[6] is not None else 0
            }


def save_risk_state(key_name, current_day=None, week_year=None, week_num=None,
                    daily_start_balance=None, weekly_start_balance=None, consecutive_losses=0):
    _init_db()
    with _connect(DB_NAME) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO risk_state (
                    key_name,
                    current_day,
                    week_year,
                    week_num,
                    daily_start_balance,
                    weekly_start_balance,
                    consecutive_losses
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    current_day = VALUES(current_day),
                    week_year = VALUES(week_year),
                    week_num = VALUES(week_num),
                    daily_start_balance = VALUES(daily_start_balance),
                    weekly_start_balance = VALUES(weekly_start_balance),
                    consecutive_losses = VALUES(consecutive_losses)
                """,
                (
                    key_name,
                    current_day,
                    week_year,
                    week_num,
                    daily_start_balance,
                    weekly_start_balance,
                    consecutive_losses
                )
            )

import logging
from datetime import datetime
import os

def setup_logging(log_file="trade_log.log", level=logging.INFO):
    """
    Sets up a logger to record trading activities.

    Args:
        log_file (str): The name of the log file.
        level (int): The logging level (e.g., logging.INFO, logging.DEBUG).
    """
    log_directory = "logs"
    if not os.path.exists(log_directory):
        os.makedirs(log_directory)

    log_path = os.path.join(log_directory, log_file)

    logger = logging.getLogger(__name__)
    logger.setLevel(level)

    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')

    # File handler
    file_handler = logging.FileHandler(log_path)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    return logger

if __name__ == "__main__":
    logger = setup_logging()
    logger.info("This is an info message.")
    logger.warning("This is a warning message.")
    logger.error("This is an error message.")
    logger.debug("This is a debug message (won't be shown with INFO level).")

    # Example of logging a trade
    trade_details = {
        "symbol": "XAUUSDc",
        "order_type": "BUY",
        "volume": 0.01,
        "price": 1900.00,
        "status": "FILLED",
        "ticket": 123456
    }
    logger.info(f"TRADE EXECUTED: {trade_details}")
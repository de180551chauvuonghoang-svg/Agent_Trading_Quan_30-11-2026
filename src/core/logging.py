import sys
from pathlib import Path
from loguru import logger

def setup_logging(log_level: str = "INFO", log_dir: str = "logs"):
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    logger.remove()
    
    # Console handler
    logger.add(
        sys.stdout,
        colorize=True,
        format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
        level=log_level,
    )
    
    # File handler
    logger.add(
        f"{log_dir}/quant_{{time:YYYY-MM-DD}}.log",
        rotation="00:00",
        retention="14 days",
        level="DEBUG",
        compression="zip",
        encoding="utf-8",
    )
    return logger

# Default logger instance
setup_logging()

__all__ = ["logger", "setup_logging"]

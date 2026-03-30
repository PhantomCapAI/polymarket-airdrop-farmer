from pydantic import BaseSettings
from typing import Optional

class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "postgresql://localhost/phantom_capital"
    
    # Polymarket API
    POLYMARKET_API_KEY: str = ""
    POLYMARKET_BASE_URL: str = "https://clob.polymarket.com"
    
    # Trading Parameters
    DAILY_VOLUME_TARGET: float = 300.0
    MAX_SINGLE_TRADE_SIZE: float = 5.0
    MIN_TRADE_SIZE: float = 1.0
    MAX_OPEN_POSITIONS: int = 20
    
    # Market Selection
    MIN_DAILY_VOLUME: float = 1000.0
    MIN_DAYS_TO_RESOLUTION: int = 1
    MAX_DAYS_TO_RESOLUTION: int = 30
    
    # Risk Management
    MAX_POSITION_IMBALANCE: float = 0.75
    MAX_MARKET_EXPOSURE: float = 50.0
    TRADE_FREQUENCY_LIMIT: int = 60  # seconds between trades
    
    # Rewards
    LIQUIDITY_REWARD_MULTIPLIER: float = 1.0
    VOLUME_REWARD_MULTIPLIER: float = 0.1
    
    # System
    LOG_LEVEL: str = "INFO"
    TRADING_HOURS_START: int = 8
    TRADING_HOURS_END: int = 22
    
    class Config:
        env_file = ".env"
        case_sensitive = True

settings = Settings()

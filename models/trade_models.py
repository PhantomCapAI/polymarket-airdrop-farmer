from sqlalchemy import Column, String, Float, Integer, DateTime, Boolean, Enum
from sqlalchemy.sql import func
from models.base import Base
import enum
import uuid

class TradeDirection(enum.Enum):
    BUY = "buy"
    SELL = "sell"

class OrderType(enum.Enum):
    MARKET = "market"
    LIMIT = "limit"

class FarmingTrade(Base):
    __tablename__ = "farming_trades"
    
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    market_id = Column(String, nullable=False)
    market_question = Column(String, nullable=False)
    category = Column(String, nullable=False)
    direction = Column(Enum(TradeDirection), nullable=False)
    size = Column(Float, nullable=False)
    entry_price = Column(Float, nullable=False)
    exit_price = Column(Float)
    pnl = Column(Float)
    order_type = Column(Enum(OrderType), nullable=False)
    order_id = Column(String)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    closed_at = Column(DateTime(timezone=True))

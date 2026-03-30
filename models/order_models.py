from sqlalchemy import Column, String, Float, Enum, DateTime, Boolean
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.sql import func
from models.base import Base, TimestampMixin
import uuid
import enum

class OrderSide(str, enum.Enum):
    YES = "YES"
    NO = "NO"

class OrderStatus(str, enum.Enum):
    OPEN = "open"
    CANCELLED = "cancelled"
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"

class LiquidityOrder(Base, TimestampMixin):
    __tablename__ = "liquidity_orders"
    
    id = Column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    market_id = Column(String, nullable=False, index=True)
    side = Column(Enum(OrderSide), nullable=False)
    price = Column(Float, nullable=False)
    size = Column(Float, nullable=False)
    filled_size = Column(Float, default=0.0)
    distance_from_midpoint = Column(Float, nullable=False)
    status = Column(Enum(OrderStatus), default=OrderStatus.OPEN)
    reward_score = Column(Float, default=0.0)
    cancelled_at = Column(DateTime(timezone=True))
    filled_at = Column(DateTime(timezone=True))
    polymarket_order_id = Column(String, unique=True, nullable=False)
    last_checked = Column(DateTime(timezone=True), server_default=func.now())

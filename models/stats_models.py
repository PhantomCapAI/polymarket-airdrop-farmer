from sqlalchemy import Column, Date, Integer, Float, String, Boolean, DateTime
from models.base import Base

class DailyStats(Base):
    __tablename__ = "daily_stats"
    
    date = Column(Date, primary_key=True)
    total_volume = Column(Float, default=0.0)
    trade_count = Column(Integer, default=0)
    unique_markets = Column(Integer, default=0)
    unique_categories = Column(Integer, default=0)
    liquidity_rewards_earned = Column(Float, default=0.0)
    maker_rebates_earned = Column(Float, default=0.0)
    farming_pnl = Column(Float, default=0.0)
    active_hours = Column(Float, default=0.0)
    reward_score_total = Column(Float, default=0.0)

class MarketSelection(Base):
    __tablename__ = "market_selection"
    
    market_id = Column(String, primary_key=True)
    question = Column(String, nullable=False)
    category = Column(String, nullable=False)
    daily_volume = Column(Float, nullable=False)
    midpoint = Column(Float, nullable=False)
    days_to_resolution = Column(Integer, nullable=False)
    has_rewards = Column(Boolean, default=False)
    sponsor_rewards = Column(Boolean, default=False)
    selected = Column(Boolean, default=False)
    last_checked = Column(DateTime(timezone=True), nullable=False)

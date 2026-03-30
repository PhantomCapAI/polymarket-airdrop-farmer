from sqlalchemy.orm import Session
from sqlalchemy import func, desc
from models.trade_models import FarmingTrade
from models.order_models import LiquidityOrder, OrderStatus
from models.stats_models import DailyStats
from config.settings import settings
import structlog
from datetime import datetime, date, timedelta
from typing import Dict, Optional

logger = structlog.get_logger()

class RiskManager:
    """Risk management system for trading operations"""
    
    def __init__(self, db: Session):
        self.db = db
    
    async def can_place_orders(self) -> bool:
        """Check if new orders can be placed based on risk limits"""
        try:
            # Check daily loss limit
            if not await self._check_daily_loss_limit():
                return False
            
            # Check position size limits
            if not await self._check_position_limits():
                return False
            
            # Check volume limits
            if not await self._check_volume_limits():
                return False
            
            return True
            
        except Exception as e:
            logger.error("Risk check failed", error=str(e))
            return False
    
    async def _check_daily_loss_limit(self) -> bool:
        """Check if daily loss limit is exceeded"""
        try:
            today = date.today()
            today_stats = self.db.query(DailyStats).filter(
                DailyStats.date == today
            ).first()
            
            if not today_stats:
                return True  # No trades today, OK to proceed
            
            daily_pnl = today_stats.farming_pnl or 0.0
            
            if daily_pnl <= -settings.MAX_DAILY_LOSS:
                logger.warning(
                    "Daily loss limit exceeded",
                    daily_pnl=daily_pnl,
                    limit=settings.MAX_DAILY_LOSS
                )
                return False
            
            return True
            
        except Exception as e:
            logger.error("Failed to check daily loss limit", error=str(e))
            return False
    
    async def _check_position_limits(self) -> bool:
        """Check if position size limits are exceeded"""
        try:
            # Get open positions
            open_trades = self.db.query(FarmingTrade).filter(
                FarmingTrade.exit_price.is_(None)
            ).all()
            
            # Calculate total exposure
            total_exposure = 0.0
            for trade in open_trades:
                exposure = trade.size * trade.entry_price
                total_exposure += abs(exposure)
            
            if total_exposure >= settings.MAX_POSITION_SIZE:
                logger.warning(
                    "Position size limit exceeded",
                    total_exposure=total_exposure,
                    limit=settings.MAX_POSITION_SIZE
                )
                return False
            
            return True
            
        except Exception as e:
            logger.error("Failed to check position limits", error=str(e))
            return False
    
    async def _check_volume_limits(self) -> bool:
        """Check if daily volume limits are within bounds"""
        try:
            today = date.today()
            today_stats = self.db.query(DailyStats).filter(
                DailyStats.date == today
            ).first()
            
            if not today_stats:
                return True  # No trades today, OK to proceed
            
            daily_volume = today_stats.total_volume or 0.0
            
            # Check minimum volume requirement
            if daily_volume < settings.MIN_DAILY_VOLUME:
                return True  # Need more volume, OK to trade
            
            # Check maximum volume limit
            if daily_volume >= settings.MAX_DAILY_VOLUME:
                logger.info(
                    "Daily volume target reached",
                    daily_volume=daily_volume,
                    limit=settings.MAX_DAILY_VOLUME
                )
                return False
            
            return True
            
        except Exception as e:
            logger.error("Failed to check volume limits", error=str(e))
            return False
    
    def calculate_position_size(self, price: float, max_risk_usd: float = 10.0) -> float:
        """Calculate appropriate position size based on price and risk"""
        try:
            # Simple position sizing: risk a maximum of $10 per trade
            max_tokens = max_risk_usd / price
            
            # Ensure minimum viable position (at least $2)
            min_tokens = 2.0 / price
            
            # Use random size between min and max for natural appearance
            import random
            size = random.uniform(min_tokens, max_tokens)
            
            return round(size, 2)
            
        except Exception as e:
            logger.error("Failed to calculate position size", error=str(e))
            return 5.0  # Default fallback size
    
    def should_close_position(self, trade: FarmingTrade) -> bool:
        """Determine if a position should be closed"""
        try:
            if not trade or trade.exit_price is not None:
                return False
            
            # Time-based closure (positions older than 48 hours)
            age_hours = (datetime.now() - trade.created_at).total_seconds() / 3600
            if age_hours > 48:
                logger.info("Position flagged for time-based closure", trade_id=str(trade.id))
                return True
            
            # PnL-based closure would require current market price
            # This is simplified - in production, fetch current price and calculate PnL
            
            return False
            
        except Exception as e:
            logger.error("Failed to check position closure", trade_id=str(trade.id), error=str(e))
            return False
    
    async def get_risk_metrics(self) -> Dict:
        """Get current risk metrics and exposure"""
        try:
            today = date.today()
            
            # Today's stats
            today_stats = self.db.query(DailyStats).filter(
                DailyStats.date == today
            ).first()
            
            # Open positions
            open_trades = self.db.query(FarmingTrade).filter(
                FarmingTrade.exit_price.is_(None)
            ).all()
            
            # Calculate exposures
            total_exposure = sum(
                abs(trade.size * trade.entry_price) for trade in open_trades
            )
            
            # Active orders
            active_orders = self.db.query(LiquidityOrder).filter(
                LiquidityOrder.status == OrderStatus.OPEN
            ).count()
            
            return {
                "daily_pnl": today_stats.farming_pnl if today_stats else 0.0,
                "daily_volume": today_stats.total_volume if today_stats else 0.0,
                "total_exposure": total_exposure,
                "open_positions": len(open_trades),
                "active_orders": active_orders,
                "limits": {
                    "max_daily_loss": settings.MAX_DAILY_LOSS,
                    "max_position_size": settings.MAX_POSITION_SIZE,
                    "min_daily_volume": settings.MIN_DAILY_VOLUME,
                    "max_daily_volume": settings.MAX_DAILY_VOLUME
                },
                "utilization": {
                    "loss_limit": abs(today_stats.farming_pnl) / settings.MAX_DAILY_LOSS if today_stats and today_stats.farming_pnl < 0 else 0.0,
                    "position_limit": total_exposure / settings.MAX_POSITION_SIZE,
                    "volume_progress": (today_stats.total_volume if today_stats else 0.0) / settings.MAX_DAILY_VOLUME
                }
            }
            
        except Exception as e:
            logger.error("Failed to get risk metrics", error=str(e))
            return {}

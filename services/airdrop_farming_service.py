from sqlalchemy.orm import Session
from sqlalchemy import func, desc
from models.trade_models import FarmingTrade, TradeDirection, OrderType
from models.stats_models import MarketSelection, DailyStats
from utils.market_client import PolymarketClient
from utils.risk_management import RiskManager
from config.settings import settings
import random
import asyncio
import structlog
from datetime import datetime, timedelta, date
from typing import List, Dict, Optional

logger = structlog.get_logger()

class AirdropFarmingService:
    def __init__(self, db: Session):
        self.db = db
        self.client = PolymarketClient()
        self.risk_manager = RiskManager(db)
        
        # Behavioral patterns for organic appearance
        self.daily_start_hour = random.randint(7, 11)  # 7am-11am UTC
        self.daily_end_hour = random.randint(21, 25) % 24  # 9pm-1am UTC
        self.last_trade_time = None
        self.consecutive_losses = 0
        self.circuit_breaker_until = None
    
    async def execute_farming_session(self) -> None:
        """Execute a farming session with natural patterns"""
        if not self._is_active_hours():
            return
            
        if self.circuit_breaker_until and datetime.now() < self.circuit_breaker_until:
            logger.info("Circuit breaker active, skipping farming")
            return
        
        if not await self.risk_manager.can_place_orders():
            logger.warning("Risk limits exceeded, skipping farming")
            return
        
        try:
            # Select markets for this session
            markets = await self._select_diverse_markets()
            if not markets:
                logger.warning("No suitable markets for farming")
                return
            
            # Execute trades across selected markets
            trades_made = 0
            target_trades = random.randint(3, 8)  # 3-8 trades per session
            
            for market in markets[:target_trades]:
                if await self._execute_market_trade(market):
                    trades_made += 1
                    
                    # Random delay between trades (1-8 minutes)
                    delay_minutes = random.uniform(1, 8)
                    await asyncio.sleep(delay_minutes * 60)
            
            logger.info("Farming session completed", trades_made=trades_made)
            
        except Exception as e:
            logger.error("Farming session failed", error=str(e))
    
    async def close_expiring_positions(self) -> None:
        """Close positions on markets resolving soon"""
        try:
            # Find open trades on markets resolving within 24 hours
            tomorrow = datetime.now() + timedelta(hours=24)
            
            expiring_markets = self.db.query(MarketSelection).filter(
                MarketSelection.resolution_time <= tomorrow,
                MarketSelection.resolution_time.isnot(None)
            ).all()
            
            for market in expiring_markets:
                await self._close_market_positions(market.market_id)
                
        except Exception as e:
            logger.error("Failed to close expiring positions", error=str(e))
    
    async def update_daily_stats(self) -> None:
        """Calculate and update daily statistics"""
        try:
            today = date.today()
            
            # Get or create today's stats
            stats = self.db.query(DailyStats).filter(
                DailyStats.date == today
            ).first()
            
            if not stats:
                stats = DailyStats(date=today)
                self.db.add(stats)
            
            # Calculate today's metrics
            today_trades = self.db.query(FarmingTrade).filter(
                func.date(FarmingTrade.created_at) == today
            ).all()
            
            # Volume and count
            stats.total_volume = sum(
                trade.size * trade.entry_price for trade in today_trades
            )
            stats.trade_count = len(today_trades)
            
            # Unique markets and categories
            unique_markets = set(trade.market_id for trade in today_trades)
            unique_categories = set(trade.category for trade in today_trades)
            
            stats.unique_markets = len(unique_markets)
            stats.unique_categories = len(unique_categories)
            
            # PnL calculation
            closed_trades = [trade for trade in today_trades if trade.pnl is not None]
            stats.farming_pnl = sum(trade.pnl for trade in closed_trades)
            
            # TODO: Add liquidity rewards and maker rebates from external data
            # This would require integration with Polymarket rewards API
            
            # Active hours (estimate based on trade times)
            if today_trades:
                first_trade = min(trade.created_at for trade in today_trades)
                last_trade = max(trade.created_at for trade in today_trades)
                stats.active_hours = (last_trade - first_trade).total_seconds() / 3600
            
            self.db.commit()
            
            logger.info(
                "Daily stats updated",
                date=today,
                volume=stats.total_volume,
                trades=stats.trade_count,
                pnl=stats.farming_pnl
            )
            
        except Exception as e:
            logger.error("Failed to update daily stats", error=str(e))
            self.db.rollback()
    
    async def _select_diverse_markets(self) -> List[MarketSelection]:
        """Select diverse markets for farming"""
        try:
            # Get available markets that meet farming criteria
            available_markets = self.db.query(MarketSelection).filter(
                MarketSelection.selected == True,
                MarketSelection.days_to_resolution > 1  # At least 1 day to resolution
            ).all()
            
            if not available_markets:
                return []
            
            # Prioritize markets we haven't traded today
            today = date.today()
            today_markets = set(
                trade.market_id for trade in 
                self.db.query(FarmingTrade.market_id).filter(
                    func.date(FarmingTrade.created_at) == today
                ).all()
            )
            
            # Prefer untraded markets, but include some variety
            untraded = [m for m in available_markets if m.market_id not in today_markets]
            traded = [m for m in available_markets if m.market_id in today_markets]
            
            # Select mix: prioritize untraded, but include some traded for natural patterns
            selected = untraded[:6] + traded[:2]  # Max 8 markets per session
            random.shuffle(selected)
            
            return selected
            
        except Exception as e:
            logger.error("Failed to select markets", error=str(e))
            return []
    
    async def _execute_market_trade(self, market: MarketSelection) -> bool:
        """Execute a single trade on a market"""
        try:
            # Get current market data
            book = await self.client.get_market_book(market.market_id)
            if not book:
                return False
            
            midpoint = self._calculate_midpoint(book)
            
            # Determine trade parameters
            trade_params = self._generate_trade_parameters(market, midpoint)
            if not trade_params:
                return False
            
            # Execute the trade
            order = await self.client.place_order(
                market_id=market.market_id,
                side=trade_params["poly_side"],
                size=trade_params["size"],
                price=trade_params["price"]
            )
            
            if not order:
                return False
            
            # Record the trade
            trade = FarmingTrade(
                market_id=market.market_id,
                market_question=market.question,
                category=market.category,
                direction=trade_params["direction"],
                size=trade_params["size"],
                entry_price=trade_params["price"],
                order_type=OrderType.LIMIT,
                polymarket_order_id=order.get("orderID", "")
            )
            
            self.db.add(trade)
            self.db.commit()
            
            logger.info(
                "Farming trade executed",
                market_id=market.market_id,
                direction=trade_params["direction"],
                size=trade_params["size"],
                price=trade_params["price"]
            )
            
            # Schedule position closure for later
            self._schedule_position_closure(trade)
            
            return True
            
        except Exception as e:
            logger.error(
                "Failed to execute trade",
                market_id=market.market_id,
                error=str(e)
            )
            self.db.rollback()
            return False
    
    def _generate_trade_parameters(self, market: MarketSelection, midpoint: float) -> Optional[Dict]:
        """Generate natural trade parameters"""
        try:
            # Position size: $2-8 USD equivalent
            position_usd = random.uniform(2, 8)
            
            # Determine side based on market bias and contrarian strategy
            is_contrarian = random.random() < 0.3  # 30% chance of contrarian trade
            
            if is_contrarian and (midpoint > 0.85 or midpoint < 0.15):
                # Take contrarian position on heavily skewed markets
                if midpoint > 0.85:
                    # Market heavily favors YES, buy NO
                    direction = TradeDirection.BUY
                    side = "NO"
                    price = min(0.99, midpoint + random.uniform(0.01, 0.05))
                else:
                    # Market heavily favors NO, buy YES  
                    direction = TradeDirection.BUY
                    side = "YES"
                    price = max(0.01, midpoint - random.uniform(0.01, 0.05))
            else:
                # Normal trade - slightly random bias
                if random.random() > 0.5:
                    direction = TradeDirection.BUY
                    side = "YES" if random.random() > 0.5 else "NO"
                    price_adjustment = random.uniform(-0.02, 0.02)
                    price = max(0.01, min(0.99, midpoint + price_adjustment))
                else:
                    direction = TradeDirection.SELL
                    side = "YES" if random.random() > 0.5 else "NO"
                    price_adjustment = random.uniform(-0.02, 0.02)
                    price = max(0.01, min(0.99, midpoint + price_adjustment))
            
            # Convert position size to tokens
            if direction == TradeDirection.BUY:
                size = position_usd / price
            else:
                # For selling, need to account for different pricing
                size = position_usd / (1 - price) if side == "YES" else position_usd / price
            
            # Ensure minimum viable size
            if size < 1.0:
                return None
            
            return {
                "direction": direction,
                "poly_side": "BUY" if direction == TradeDirection.BUY else "SELL",
                "price": price,
                "size": size,
                "position_usd": position_usd
            }
            
        except Exception as e:
            logger.error("Failed to generate trade parameters", error=str(e))
            return None
    
    def _calculate_midpoint(self, book: Dict) -> float:
        """Calculate market midpoint"""
        try:
            bids = book.get("bids", [])
            asks = book.get("asks", [])
            
            if not bids or not asks:
                return 0.5
            
            best_bid = max(float(bid["price"]) for bid in bids)
            best_ask = min(float(ask["price"]) for ask in asks)
            
            return (best_bid + best_ask) / 2
            
        except Exception:
            return 0.5
    
    def _is_active_hours(self) -> bool:
        """Check if current time is within active trading hours"""
        current_hour = datetime.utcnow().hour
        
        # Handle day boundary crossing
        if self.daily_start_hour < self.daily_end_hour:
            return self.daily_start_hour <= current_hour < self.daily_end_hour
        else:
            return current_hour >= self.daily_start_hour or current_hour < self.daily_end_hour
    
    def _schedule_position_closure(self, trade: FarmingTrade) -> None:
        """Schedule when to close this position"""
        # For now, just log - in production, add to scheduler
        hold_hours = random.uniform(2, 48)  # Hold for 2-48 hours
        close_time = datetime.now() + timedelta(hours=hold_hours)
        
        logger.info(
            "Position closure scheduled",
            trade_id=str(trade.id),
            close_time=close_time.isoformat()
        )
    
    async def _close_market_positions(self, market_id: str) -> None:
        """Close all open positions in a specific market"""
        try:
            open_trades = self.db.query(FarmingTrade).filter(
                FarmingTrade.market_id == market_id,
                FarmingTrade.exit_price.is_(None)
            ).all()
            
            for trade in open_trades:
                # Get current market price for closure
                book = await self.client.get_market_book(market_id)
                if book:
                    midpoint = self._calculate_midpoint(book)
                    
                    # Close at market price (simplified)
                    trade.exit_price = midpoint
                    trade.closed_at = datetime.now()
                    
                    # Calculate PnL
                    if trade.direction == TradeDirection.BUY:
                        trade.pnl = (trade.exit_price - trade.entry_price) * trade.size
                    else:
                        trade.pnl = (trade.entry_price - trade.exit_price) * trade.size
                    
                    logger.info(
                        "Position closed",
                        trade_id=str(trade.id),
                        market_id=market_id,
                        exit_price=trade.exit_price,
                        pnl=trade.pnl
                    )
            
            self.db.commit()
            logger.info("Market positions closed", market_id=market_id, count=len(open_trades))
            
        except Exception as e:
            logger.error("Failed to close market positions", market_id=market_id, error=str(e))
            self.db.rollback()

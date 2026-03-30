from sqlalchemy.orm import Session
from models.order_models import LiquidityOrder, OrderStatus, OrderSide
from models.stats_models import MarketSelection
from utils.market_client import PolymarketClient
from utils.risk_management import RiskManager
from config.settings import settings
import asyncio
import random
import structlog
from datetime import datetime, timedelta

logger = structlog.get_logger()

class LiquidityService:
    def __init__(self, db: Session):
        self.db = db
        self.client = PolymarketClient()
        self.risk_manager = RiskManager(db)
    
    async def place_liquidity_orders(self, market_id: str) -> list:
        """Place symmetric liquidity orders around midpoint"""
        if not await self.risk_manager.can_place_orders():
            logger.warning("Risk limits exceeded, skipping order placement")
            return []
        
        try:
            # Get current midpoint
            midpoint = await self.client.get_midpoint(market_id)
            if not midpoint:
                logger.warning("Could not get midpoint", market_id=market_id)
                return []
            
            # Check if midpoint is in valid range for double-sided liquidity
            if midpoint < 0.10 or midpoint > 0.90:
                logger.debug("Midpoint outside optimal range", market_id=market_id, midpoint=midpoint)
                # Still proceed but with adjusted strategy
            
            orders = []
            
            # Calculate optimal prices with some randomization
            spread = random.uniform(0.01, settings.TARGET_SPREAD)  # 1-2 cent spread
            yes_price = max(0.01, midpoint - spread)
            no_price = min(0.99, 1.0 - yes_price)  # NO price is complement of YES
            
            # Calculate position sizes
            base_size_usd = random.uniform(settings.LIQUIDITY_ORDER_SIZE_MIN, 
                                         settings.LIQUIDITY_ORDER_SIZE_MAX)
            
            yes_size = base_size_usd / yes_price  # Convert to outcome tokens
            no_size = base_size_usd / no_price
            
            # Place YES buy order (buying YES tokens at yes_price)
            yes_order_resp = await self.client.place_order(
                token_id=market_id,
                side="BUY",
                size=yes_size,
                price=yes_price
            )
            
            if yes_order_resp:
                yes_order = LiquidityOrder(
                    market_id=market_id,
                    side=OrderSide.YES,
                    price=yes_price,
                    size=yes_size,
                    distance_from_midpoint=abs(yes_price - midpoint),
                    status=OrderStatus.OPEN,
                    order_id=yes_order_resp.get("orderID")
                )
                self.db.add(yes_order)
                orders.append(yes_order)
                
                logger.debug("YES order placed", 
                           market_id=market_id, 
                           price=yes_price, 
                           size=yes_size)
            
            # Add small delay between orders
            await asyncio.sleep(random.uniform(0.5, 2.0))
            
            # Place NO buy order (buying NO tokens at no_price)
            # Note: We get NO tokens by placing a sell order on YES tokens
            no_order_resp = await self.client.place_order(
                token_id=market_id,
                side="SELL", 
                size=no_size,
                price=no_price
            )
            
            if no_order_resp:
                no_order = LiquidityOrder(
                    market_id=market_id,
                    side=OrderSide.NO,
                    price=no_price,
                    size=no_size,
                    distance_from_midpoint=abs(no_price - (1.0 - midpoint)),
                    status=OrderStatus.OPEN,
                    order_id=no_order_resp.get("orderID")
                )
                self.db.add(no_order)
                orders.append(no_order)
                
                logger.debug("NO order placed", 
                           market_id=market_id, 
                           price=no_price, 
                           size=no_size)
            
            self.db.commit()
            logger.info("Liquidity orders placed", 
                       market_id=market_id, 
                       count=len(orders),
                       midpoint=midpoint)
            
            return orders
            
        except Exception as e:
            self.db.rollback()
            logger.error("Failed to place liquidity orders", 
                        market_id=market_id, error=str(e))
            return []
    
    async def refresh_all_orders(self) -> None:
        """Refresh orders for all selected markets"""
        try:
            # Cancel stale orders (older than random interval)
            stale_threshold = datetime.now() - timedelta(
                minutes=random.randint(settings.ORDER_REFRESH_MIN_MINUTES,
                                     settings.ORDER_REFRESH_MAX_MINUTES)
            )
            
            stale_orders = self.db.query(LiquidityOrder).filter(
                LiquidityOrder.status == OrderStatus.OPEN,
                LiquidityOrder.created_at < stale_threshold
            ).all()
            
            # Cancel stale orders
            cancelled_count = 0
            for order in stale_orders:
                if order.order_id:
                    success = await self.client.cancel_order(order.order_id)
                    if success:
                        order.status = OrderStatus.CANCELLED
                        order.cancelled_at = datetime.now()
                        cancelled_count += 1
                    
                    # Small delay between cancellations
                    await asyncio.sleep(random.uniform(0.1, 0.5))
            
            self.db.commit()
            
            if cancelled_count > 0:
                logger.info("Cancelled stale orders", count=cancelled_count)
            
            # Place fresh orders for markets with few/no orders
            selected_markets = self.db.query(MarketSelection).filter(
                MarketSelection.selected == True
            ).all()
            
            for market in selected_markets:
                # Check current order count for this market
                current_orders = self.db.query(LiquidityOrder).filter(
                    LiquidityOrder.market_id == market.market_id,
                    LiquidityOrder.status == OrderStatus.OPEN
                ).count()
                
                # Place orders if we have less than 2 (one for each side)
                if current_orders < 2:
                    await self.place_liquidity_orders(market.market_id)
                    # Small delay between markets
                    await asyncio.sleep(random.uniform(1.0, 3.0))
            
        except Exception as e:
            logger.error("Order refresh failed", error=str(e))
        finally:
            await self.client.close()
    
    async def calculate_reward_scores(self) -> None:
        """Calculate reward scores for open orders based on distance from midpoint"""
        try:
            open_orders = self.db.query(LiquidityOrder).filter(
                LiquidityOrder.status == OrderStatus.OPEN
            ).all()
            
            for order in open_orders:
                # Get current midpoint
                current_midpoint = await self.client.get_midpoint(order.market_id)
                if not current_midpoint:
                    continue
                
                # Update distance from midpoint
                if order.side == OrderSide.YES:
                    distance = abs(order.price - current_midpoint)
                else:
                    distance = abs(order.price - (1.0 - current_midpoint))
                
                order.distance_from_midpoint = distance
                
                # Calculate reward score (quadratic - closer = exponentially better)
                # Score decreases quadratically with distance
                max_distance = 0.10  # 10 cents max distance for scoring
                if distance < max_distance:
                    normalized_distance = distance / max_distance
                    score = (1.0 - normalized_distance) ** 2  # Quadratic scoring
                else:
                    score = 0.0
                
                order.reward_score = score
            
            self.db.commit()
            logger.debug("Updated reward scores", orders_count=len(open_orders))
            
        except Exception as e:
            logger.error("Reward score calculation failed", error=str(e))
            self.db.rollback()
        finally:
            await self.client.close()
    
    async def check_order_status(self) -> None:
        """Check status of open orders and update database"""
        try:
            # Get all our open orders from Polymarket
            user_orders = await self.client.get_user_orders()
            active_order_ids = {order.get("orderID") for order in user_orders}
            
            # Update database orders that are no longer active
            db_orders = self.db.query(LiquidityOrder).filter(
                LiquidityOrder.status == OrderStatus.OPEN
            ).all()
            
            filled_count = 0
            for db_order in db_orders:
                if db_order.order_id and db_order.order_id not in active_order_ids:
                    # Order was filled or cancelled externally
                    db_order.status = OrderStatus.FILLED
                    db_order.filled_at = datetime.now()
                    filled_count += 1
            
            if filled_count > 0:
                self.db.commit()
                logger.info("Updated filled orders", count=filled_count)
            
        except Exception as e:
            logger.error("Order status check failed", error=str(e))
        finally:
            await self.client.close()

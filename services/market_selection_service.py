from sqlalchemy.orm import Session
from models.stats_models import MarketSelection
from utils.market_client import PolymarketClient
from config.settings import settings
from datetime import datetime, timedelta
import structlog
import asyncio

logger = structlog.get_logger()

class MarketSelectionService:
    def __init__(self, db: Session):
        self.db = db
        self.client = PolymarketClient()
    
    async def update_market_selection(self) -> None:
        """Update market selection based on criteria"""
        try:
            # Fetch all active markets
            markets = await self.client.get_markets()
            logger.info("Fetched markets", count=len(markets))
            
            selected_markets = []
            
            for event in markets:
                for market in event.get("markets", []):
                    if await self._evaluate_market(event, market):
                        selected_markets.append((event, market))
            
            # Update database
            await self._update_database(selected_markets)
            
            logger.info("Market selection updated", 
                       total_markets=len(markets), 
                       selected=len(selected_markets))
            
        except Exception as e:
            logger.error("Market selection update failed", error=str(e))
        finally:
            await self.client.close()
    
    async def _evaluate_market(self, event: dict, market: dict) -> bool:
        """Evaluate if market meets selection criteria"""
        try:
            # Check volume requirement
            volume_24h = market.get("volume24hr", 0)
            if volume_24h < settings.MIN_MARKET_VOLUME:
                return False
            
            # Check time to resolution
            end_date_iso = event.get("endDate")
            if not end_date_iso:
                return False
            
            end_date = datetime.fromisoformat(end_date_iso.replace('Z', '+00:00'))
            days_to_resolution = (end_date - datetime.now()).days
            
            if days_to_resolution < settings.MIN_DAYS_TO_RESOLUTION:
                return False
            
            # Check midpoint range (avoid extreme probability markets)
            token_id = market.get("clobTokenIds", [""])[0]  # YES token
            if not token_id:
                return False
            
            midpoint = await self.client.get_midpoint(token_id)
            if not midpoint or midpoint < 0.15 or midpoint > 0.85:
                return False
            
            # Check if market has active order book
            book = await self.client.get_market_book(token_id)
            if not book or not book.get("bids") or not book.get("asks"):
                return False
            
            return True
            
        except Exception as e:
            logger.error("Market evaluation failed", 
                        market_id=market.get("clobTokenIds", ["unknown"])[0], 
                        error=str(e))
            return False
    
    async def _update_database(self, selected_markets: list) -> None:
        """Update database with selected markets"""
        try:
            # Mark all markets as not selected
            self.db.query(MarketSelection).update({"selected": False})
            
            for event, market in selected_markets:
                token_id = market.get("clobTokenIds", [""])[0]
                if not token_id:
                    continue
                
                midpoint = await self.client.get_midpoint(token_id)
                
                # Check if market already exists
                existing = self.db.query(MarketSelection).filter(
                    MarketSelection.market_id == token_id
                ).first()
                
                end_date = datetime.fromisoformat(event.get("endDate", "").replace('Z', '+00:00'))
                days_to_resolution = (end_date - datetime.now()).days
                
                if existing:
                    # Update existing
                    existing.question = event.get("title", "")
                    existing.category = event.get("category", "")
                    existing.daily_volume = market.get("volume24hr", 0)
                    existing.midpoint = midpoint or 0.5
                    existing.days_to_resolution = days_to_resolution
                    existing.selected = True
                    existing.last_checked = datetime.now()
                else:
                    # Create new
                    market_selection = MarketSelection(
                        market_id=token_id,
                        question=event.get("title", ""),
                        category=event.get("category", ""),
                        daily_volume=market.get("volume24hr", 0),
                        midpoint=midpoint or 0.5,
                        days_to_resolution=days_to_resolution,
                        has_rewards=True,  # Assume all selected markets have rewards
                        sponsor_rewards=False,  # Would need to check rewards API
                        selected=True,
                        last_checked=datetime.now()
                    )
                    self.db.add(market_selection)
            
            self.db.commit()
            logger.info("Database updated with selected markets")
            
        except Exception as e:
            logger.error("Database update failed", error=str(e))
            self.db.rollback()
    
    async def get_selected_markets(self) -> list:
        """Get currently selected markets"""
        return self.db.query(MarketSelection).filter(
            MarketSelection.selected == True
        ).order_by(MarketSelection.daily_volume.desc()).all()

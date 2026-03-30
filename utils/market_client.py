import httpx
from py_clob_client import ClobClient
from py_clob_client.clob_types import OrderArgs
from config.settings import settings
import structlog
from typing import Dict, Optional, List
import asyncio
import json

logger = structlog.get_logger()

class PolymarketClient:
    """Client for interacting with Polymarket CLOB API"""
    
    def __init__(self):
        self.client = ClobClient(
            host="https://clob.polymarket.com",
            key=settings.PRIVATE_KEY,
            chain_id=settings.CHAIN_ID
        )
        self.http_client = httpx.AsyncClient(timeout=30.0)
        self.rate_limit_delay = 0.5  # 500ms between requests
        self.last_request_time = 0
    
    async def __aenter__(self):
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.http_client.aclose()
    
    async def _rate_limit(self):
        """Implement rate limiting"""
        import time
        current_time = time.time()
        time_since_last = current_time - self.last_request_time
        
        if time_since_last < self.rate_limit_delay:
            await asyncio.sleep(self.rate_limit_delay - time_since_last)
        
        self.last_request_time = time.time()
    
    async def get_markets(self, active_only: bool = True) -> List[Dict]:
        """Get list of markets from Polymarket"""
        try:
            await self._rate_limit()
            
            url = "https://gamma-api.polymarket.com/markets"
            params = {
                "limit": 100,
                "active": "true" if active_only else "false",
                "closed": "false"
            }
            
            response = await self.http_client.get(url, params=params)
            response.raise_for_status()
            
            data = response.json()
            logger.info("Fetched markets", count=len(data.get("data", [])))
            
            return data.get("data", [])
            
        except Exception as e:
            logger.error("Failed to fetch markets", error=str(e))
            return []
    
    async def get_market_book(self, market_id: str) -> Optional[Dict]:
        """Get order book for a specific market"""
        try:
            await self._rate_limit()
            
            url = f"https://clob.polymarket.com/book"
            params = {"token_id": market_id}
            
            response = await self.http_client.get(url, params=params)
            response.raise_for_status()
            
            book = response.json()
            
            # Validate book structure
            if "bids" not in book or "asks" not in book:
                logger.warning("Invalid book structure", market_id=market_id)
                return None
            
            return book
            
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                logger.warning("Market not found", market_id=market_id)
            else:
                logger.error("HTTP error fetching book", market_id=market_id, status=e.response.status_code)
            return None
        except Exception as e:
            logger.error("Failed to fetch market book", market_id=market_id, error=str(e))
            return None
    
    async def place_order(
        self, 
        market_id: str, 
        side: str, 
        size: float, 
        price: float,
        order_type: str = "GTC"
    ) -> Optional[Dict]:
        """Place an order on Polymarket"""
        try:
            await self._rate_limit()
            
            # Create order arguments
            order_args = OrderArgs(
                token_id=market_id,
                price=str(price),
                size=str(size),
                side=side.upper(),
                feeRateBps=0,
                nonce=None,
                expiration=None
            )
            
            # Sign and place order
            signed_order = self.client.create_order(order_args)
            order_response = self.client.post_order(signed_order)
            
            if order_response.get("success"):
                logger.info(
                    "Order placed successfully",
                    market_id=market_id,
                    side=side,
                    size=size,
                    price=price,
                    order_id=order_response.get("orderID")
                )
                return order_response
            else:
                logger.error(
                    "Order placement failed",
                    market_id=market_id,
                    response=order_response
                )
                return None
                
        except Exception as e:
            logger.error(
                "Failed to place order",
                market_id=market_id,
                side=side,
                size=size,
                price=price,
                error=str(e)
            )
            return None
    
    async def cancel_order(self, order_id: str) -> bool:
        """Cancel an existing order"""
        try:
            await self._rate_limit()
            
            response = self.client.cancel_order(order_id)
            
            if response.get("success"):
                logger.info("Order cancelled", order_id=order_id)
                return True
            else:
                logger.warning("Order cancellation failed", order_id=order_id, response=response)
                return False
                
        except Exception as e:
            logger.error("Failed to cancel order", order_id=order_id, error=str(e))
            return False
    
    async def get_order_status(self, order_id: str) -> Optional[Dict]:
        """Get status of a specific order"""
        try:
            await self._rate_limit()
            
            url = f"https://clob.polymarket.com/order/{order_id}"
            response = await self.http_client.get(url)
            response.raise_for_status()
            
            order_data = response.json()
            logger.debug("Order status retrieved", order_id=order_id, status=order_data.get("status"))
            
            return order_data
            
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                logger.warning("Order not found", order_id=order_id)
            else:
                logger.error("HTTP error fetching order", order_id=order_id, status=e.response.status_code)
            return None
        except Exception as e:
            logger.error("Failed to get order status", order_id=order_id, error=str(e))
            return None
    
    async def get_user_orders(self, market_id: str = None, status: str = None) -> List[Dict]:
        """Get user's orders, optionally filtered by market and status"""
        try:
            await self._rate_limit()
            
            params = {}
            if market_id:
                params["market"] = market_id
            if status:
                params["status"] = status
            
            # Note: This endpoint may require authentication headers
            url = "https://clob.polymarket.com/orders"
            response = await self.http_client.get(url, params=params)
            response.raise_for_status()
            
            orders = response.json()
            return orders.get("data", [])
            
        except Exception as e:
            logger.error("Failed to fetch user orders", error=str(e))
            return []
    
    async def get_market_trades(self, market_id: str, limit: int = 100) -> List[Dict]:
        """Get recent trades for a market"""
        try:
            await self._rate_limit()
            
            url = "https://clob.polymarket.com/trades"
            params = {
                "market": market_id,
                "limit": limit
            }
            
            response = await self.http_client.get(url, params=params)
            response.raise_for_status()
            
            trades = response.json()
            return trades.get("data", [])
            
        except Exception as e:
            logger.error("Failed to fetch market trades", market_id=market_id, error=str(e))
            return []
    
    async def get_user_positions(self) -> List[Dict]:
        """Get user's current positions"""
        try:
            await self._rate_limit()
            
            # This would typically require authenticated request to user's portfolio endpoint
            url = f"https://gamma-api.polymarket.com/positions"
            params = {"user": settings.WALLET_ADDRESS}
            
            response = await self.http_client.get(url, params=params)
            response.raise_for_status()
            
            positions = response.json()
            return positions.get("data", [])
            
        except Exception as e:
            logger.error("Failed to fetch user positions", error=str(e))
            return []

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query
from sqlalchemy.orm import Session
from sqlalchemy import func, desc
from models.base import SessionLocal
from models.trade_models import FarmingTrade
from models.order_models import LiquidityOrder, OrderStatus
from models.stats_models import DailyStats, MarketSelection
from api.auth import verify_token
from services.liquidity_service import LiquidityService
from services.airdrop_farming_service import AirdropFarmingService
from utils.telegram_alerts import TelegramAlerts
from datetime import datetime, timedelta, date
import structlog
import pandas as pd
import io
import json

logger = structlog.get_logger()
router = APIRouter()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Global state for trading control
trading_paused = False

@router.get("/health")
async def health_check():
    return {"status": "ok", "timestamp": datetime.now().isoformat()}

@router.get("/dashboard")
async def get_dashboard(
    db: Session = Depends(get_db),
    token: dict = Depends(verify_token)
):
    """Get comprehensive dashboard stats"""
    try:
        today = date.today()
        
        # Today's stats
        today_stats = db.query(DailyStats).filter(DailyStats.date == today).first()
        
        # Recent trades
        trades_today = db.query(FarmingTrade).filter(
            func.date(FarmingTrade.created_at) == today
        ).count()
        
        # Active orders
        active_orders = db.query(LiquidityOrder).filter(
            LiquidityOrder.status == OrderStatus.OPEN
        ).count()
        
        # Total PnL (all time)
        total_pnl = db.query(
            func.sum(FarmingTrade.pnl)
        ).filter(
            FarmingTrade.pnl.isnot(None)
        ).scalar() or 0.0
        
        # Weekly volume
        week_ago = today - timedelta(days=7)
        weekly_volume = db.query(
            func.sum(DailyStats.total_volume)
        ).filter(
            DailyStats.date >= week_ago
        ).scalar() or 0.0
        
        # Selected markets count
        selected_markets = db.query(MarketSelection).filter(
            MarketSelection.selected == True
        ).count()
        
        return {
            "today": {
                "trades": trades_today,
                "volume": today_stats.total_volume if today_stats else 0.0,
                "pnl": today_stats.farming_pnl if today_stats else 0.0,
                "liquidity_rewards": today_stats.liquidity_rewards_earned if today_stats else 0.0,
                "maker_rebates": today_stats.maker_rebates_earned if today_stats else 0.0,
            },
            "overall": {
                "active_orders": active_orders,
                "total_pnl": total_pnl,
                "weekly_volume": weekly_volume,
                "selected_markets": selected_markets,
            },
            "status": "paused" if trading_paused else "active",
            "last_updated": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error("Dashboard query failed", error=str(e))
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/dashboard/weekly")
async def get_weekly_dashboard(
    db: Session = Depends(get_db),
    token: dict = Depends(verify_token)
):
    """Get weekly report of farming activities"""
    try:
        week_ago = date.today() - timedelta(days=7)
        
        weekly_stats = db.query(DailyStats).filter(
            DailyStats.date >= week_ago
        ).order_by(DailyStats.date).all()
        
        total_volume = sum(day.total_volume for day in weekly_stats)
        total_trades = sum(day.trade_count for day in weekly_stats)
        total_rewards = sum(day.liquidity_rewards_earned + day.maker_rebates_earned for day in weekly_stats)
        total_pnl = sum(day.farming_pnl for day in weekly_stats)
        avg_markets = sum(day.unique_markets for day in weekly_stats) / len(weekly_stats) if weekly_stats else 0
        
        daily_breakdown = [
            {
                "date": day.date.isoformat(),
                "volume": day.total_volume,
                "trades": day.trade_count,
                "rewards": day.liquidity_rewards_earned + day.maker_rebates_earned,
                "pnl": day.farming_pnl,
                "markets": day.unique_markets
            }
            for day in weekly_stats
        ]
        
        return {
            "summary": {
                "total_volume": total_volume,
                "total_trades": total_trades,
                "total_rewards": total_rewards,
                "total_pnl": total_pnl,
                "avg_daily_markets": avg_markets,
                "active_days": len(weekly_stats)
            },
            "daily_breakdown": daily_breakdown,
            "period": f"{week_ago.isoformat()} to {date.today().isoformat()}"
        }
        
    except Exception as e:
        logger.error("Weekly dashboard query failed", error=str(e))
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/rewards")
async def get_rewards_breakdown(
    days: int = Query(7, description="Number of days to look back"),
    db: Session = Depends(get_db),
    token: dict = Depends(verify_token)
):
    """Get liquidity rewards and maker rebates breakdown"""
    try:
        start_date = date.today() - timedelta(days=days)
        
        stats = db.query(DailyStats).filter(
            DailyStats.date >= start_date
        ).order_by(desc(DailyStats.date)).all()
        
        total_liquidity_rewards = sum(day.liquidity_rewards_earned for day in stats)
        total_maker_rebates = sum(day.maker_rebates_earned for day in stats)
        
        breakdown = [
            {
                "date": day.date.isoformat(),
                "liquidity_rewards": day.liquidity_rewards_earned,
                "maker_rebates": day.maker_rebates_earned,
                "total_rewards": day.liquidity_rewards_earned + day.maker_rebates_earned,
                "volume": day.total_volume,
                "reward_score": day.reward_score_total
            }
            for day in stats
        ]
        
        return {
            "summary": {
                "total_liquidity_rewards": total_liquidity_rewards,
                "total_maker_rebates": total_maker_rebates,
                "total_rewards": total_liquidity_rewards + total_maker_rebates,
                "avg_daily_rewards": (total_liquidity_rewards + total_maker_rebates) / max(len(stats), 1),
                "days_analyzed": len(stats)
            },
            "daily_breakdown": breakdown
        }
        
    except Exception as e:
        logger.error("Rewards query failed", error=str(e))
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/trades")
async def get_trades(
    limit: int = Query(100, description="Maximum number of trades to return"),
    market_id: str = Query(None, description="Filter by specific market"),
    db: Session = Depends(get_db),
    token: dict = Depends(verify_token)
):
    """Get recent farming trades"""
    try:
        query = db.query(FarmingTrade)
        
        if market_id:
            query = query.filter(FarmingTrade.market_id == market_id)
            
        trades = query.order_by(
            desc(FarmingTrade.created_at)
        ).limit(limit).all()
        
        return [
            {
                "id": str(trade.id),
                "market_id": trade.market_id,
                "market_question": trade.market_question,
                "category": trade.category,
                "direction": trade.direction,
                "size": trade.size,
                "entry_price": trade.entry_price,
                "exit_price": trade.exit_price,
                "pnl": trade.pnl,
                "order_type": trade.order_type,
                "created_at": trade.created_at.isoformat(),
                "closed_at": trade.closed_at.isoformat() if trade.closed_at else None
            }
            for trade in trades
        ]
        
    except Exception as e:
        logger.error("Trades query failed", error=str(e))
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/orders")
async def get_orders(
    status: OrderStatus = Query(None, description="Filter by order status"),
    db: Session = Depends(get_db),
    token: dict = Depends(verify_token)
):
    """Get current resting limit orders"""
    try:
        query = db.query(LiquidityOrder)
        
        if status:
            query = query.filter(LiquidityOrder.status == status)
        else:
            # Default to active orders
            query = query.filter(LiquidityOrder.status == OrderStatus.OPEN)
            
        orders = query.order_by(
            desc(LiquidityOrder.created_at)
        ).all()
        
        return [
            {
                "id": str(order.id),
                "market_id": order.market_id,
                "side": order.side,
                "price": order.price,
                "size": order.size,
                "filled_size": order.filled_size,
                "remaining_size": order.size - order.filled_size,
                "distance_from_midpoint": order.distance_from_midpoint,
                "status": order.status,
                "reward_score": order.reward_score,
                "created_at": order.created_at.isoformat(),
                "polymarket_order_id": order.polymarket_order_id
            }
            for order in orders
        ]
        
    except Exception as e:
        logger.error("Orders query failed", error=str(e))
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/markets")
async def get_markets(
    selected_only: bool = Query(True, description="Return only selected markets"),
    db: Session = Depends(get_db),
    token: dict = Depends(verify_token)
):
    """Get selected markets with reward information"""
    try:
        query = db.query(MarketSelection)
        
        if selected_only:
            query = query.filter(MarketSelection.selected == True)
            
        markets = query.order_by(
            desc(MarketSelection.daily_volume)
        ).all()
        
        return [
            {
                "market_id": market.market_id,
                "question": market.question,
                "category": market.category,
                "daily_volume": market.daily_volume,
                "midpoint": market.midpoint,
                "days_to_resolution": market.days_to_resolution,
                "has_rewards": market.has_rewards,
                "sponsor_rewards": market.sponsor_rewards,
                "selected": market.selected,
                "total_liquidity": market.total_liquidity,
                "spread": market.spread,
                "last_checked": market.last_checked.isoformat() if market.last_checked else None
            }
            for market in markets
        ]
        
    except Exception as e:
        logger.error("Markets query failed", error=str(e))
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/exposure")
async def get_exposure(
    db: Session = Depends(get_db),
    token: dict = Depends(verify_token)
):
    """Get current open positions and risk assessment"""
    try:
        # Open trades (no exit price)
        open_trades = db.query(FarmingTrade).filter(
            FarmingTrade.exit_price.is_(None)
        ).all()
        
        # Calculate exposure by market
        market_exposure = {}
        total_exposure = 0.0
        
        for trade in open_trades:
            market_id = trade.market_id
            exposure = trade.size * trade.entry_price
            
            if trade.direction == "sell":
                exposure = -exposure
                
            if market_id not in market_exposure:
                market_exposure[market_id] = {
                    "market_question": trade.market_question,
                    "category": trade.category,
                    "long_exposure": 0.0,
                    "short_exposure": 0.0,
                    "net_exposure": 0.0,
                    "trade_count": 0
                }
            
            if exposure > 0:
                market_exposure[market_id]["long_exposure"] += exposure
            else:
                market_exposure[market_id]["short_exposure"] += abs(exposure)
            
            market_exposure[market_id]["net_exposure"] += exposure
            market_exposure[market_id]["trade_count"] += 1
            total_exposure += abs(exposure)
        
        # Today's PnL
        today = date.today()
        today_stats = db.query(DailyStats).filter(DailyStats.date == today).first()
        today_pnl = today_stats.farming_pnl if today_stats else 0.0
        
        return {
            "summary": {
                "total_exposure": total_exposure,
                "open_positions": len(open_trades),
                "markets_with_exposure": len(market_exposure),
                "today_pnl": today_pnl,
                "max_exposure_limit": settings.MAX_POSITION_SIZE,
                "risk_utilization": min(total_exposure / settings.MAX_POSITION_SIZE, 1.0)
            },
            "market_breakdown": market_exposure,
            "risk_status": {
                "within_limits": total_exposure <= settings.MAX_POSITION_SIZE,
                "daily_loss_limit": -settings.MAX_DAILY_LOSS,
                "current_daily_pnl": today_pnl
            }
        }
        
    except Exception as e:
        logger.error("Exposure query failed", error=str(e))
        raise HTTPException(status_code=500, detail="Internal server error")

@router.post("/settings")
async def update_settings(
    settings_update: dict,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    token: dict = Depends(verify_token)
):
    """Update risk parameters and trading settings"""
    try:
        # Validate settings
        allowed_keys = {
            "max_position_size", "max_daily_loss", "min_daily_volume", 
            "max_daily_volume", "liquidity_reward_threshold"
        }
        
        invalid_keys = set(settings_update.keys()) - allowed_keys
        if invalid_keys:
            raise HTTPException(
                status_code=400, 
                detail=f"Invalid settings keys: {invalid_keys}"
            )
        
        # Update settings in memory (in production, store in database)
        from config.settings import settings
        for key, value in settings_update.items():
            if hasattr(settings, key.upper()):
                setattr(settings, key.upper(), value)
        
        logger.info("Settings updated", settings=settings_update)
        
        return {
            "status": "success",
            "message": "Settings updated successfully",
            "updated_settings": settings_update
        }
        
    except Exception as e:
        logger.error("Settings update failed", error=str(e))
        raise HTTPException(status_code=500, detail="Internal server error")

@router.post("/pause")
async def pause_trading(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    token: dict = Depends(verify_token)
):
    """Pause all trading activities"""
    global trading_paused
    
    try:
        trading_paused = True
        
        # Cancel all open orders in background
        background_tasks.add_task(cancel_all_orders, db)
        
        # Send Telegram alert
        alerts = TelegramAlerts()
        background_tasks.add_task(
            alerts.send_alert,
            "🚫 Trading paused by user command. All open orders being cancelled."
        )
        
        logger.info("Trading paused by user")
        
        return {
            "status": "paused",
            "message": "Trading activities paused. Cancelling all open orders.",
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error("Failed to pause trading", error=str(e))
        raise HTTPException(status_code=500, detail="Internal server error")

@router.post("/resume")
async def resume_trading(
    background_tasks: BackgroundTasks,
    token: dict = Depends(verify_token)
):
    """Resume trading activities"""
    global trading_paused
    
    try:
        trading_paused = False
        
        # Send Telegram alert
        alerts = TelegramAlerts()
        background_tasks.add_task(
            alerts.send_alert,
            "✅ Trading resumed by user command. Bot will restart activities."
        )
        
        logger.info("Trading resumed by user")
        
        return {
            "status": "active", 
            "message": "Trading activities resumed",
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error("Failed to resume trading", error=str(e))
        raise HTTPException(status_code=500, detail="Internal server error")

@router.get("/export")
async def export_data(
    table: str = Query("all", description="Table to export: all, trades, orders, stats"),
    format: str = Query("excel", description="Export format: excel, csv"),
    days: int = Query(30, description="Number of days of data to export"),
    db: Session = Depends(get_db),
    token: dict = Depends(verify_token)
):
    """Export data to Excel or CSV"""
    try:
        start_date = datetime.now() - timedelta(days=days)
        
        dataframes = {}
        
        if table in ["all", "trades"]:
            trades = db.query(FarmingTrade).filter(
                FarmingTrade.created_at >= start_date
            ).all()
            
            trades_data = [
                {
                    "ID": str(trade.id),
                    "Market ID": trade.market_id,
                    "Question": trade.market_question,
                    "Category": trade.category,
                    "Direction": trade.direction,
                    "Size": trade.size,
                    "Entry Price": trade.entry_price,
                    "Exit Price": trade.exit_price,
                    "PnL": trade.pnl,
                    "Order Type": trade.order_type,
                    "Created At": trade.created_at,
                    "Closed At": trade.closed_at
                }
                for trade in trades
            ]
            dataframes["trades"] = pd.DataFrame(trades_data)
        
        if table in ["all", "orders"]:
            orders = db.query(LiquidityOrder).filter(
                LiquidityOrder.created_at >= start_date
            ).all()
            
            orders_data = [
                {
                    "ID": str(order.id),
                    "Market ID": order.market_id,
                    "Side": order.side,
                    "Price": order.price,
                    "Size": order.size,
                    "Filled Size": order.filled_size,
                    "Distance from Midpoint": order.distance_from_midpoint,
                    "Status": order.status,
                    "Reward Score": order.reward_score,
                    "Created At": order.created_at,
                    "Cancelled At": order.cancelled_at,
                    "Filled At": order.filled_at
                }
                for order in orders
            ]
            dataframes["orders"] = pd.DataFrame(orders_data)
        
        if table in ["all", "stats"]:
            stats = db.query(DailyStats).filter(
                DailyStats.date >= start_date.date()
            ).all()
            
            stats_data = [
                {
                    "Date": stat.date,
                    "Total Volume": stat.total_volume,
                    "Trade Count": stat.trade_count,
                    "Unique Markets": stat.unique_markets,
                    "Unique Categories": stat.unique_categories,
                    "Liquidity Rewards": stat.liquidity_rewards_earned,
                    "Maker Rebates": stat.maker_rebates_earned,
                    "Farming PnL": stat.farming_pnl,
                    "Active Hours": stat.active_hours,
                    "Reward Score Total": stat.reward_score_total
                }
                for stat in stats
            ]
            dataframes["daily_stats"] = pd.DataFrame(stats_data)
        
        # Create file
        if format == "excel":
            output = io.BytesIO()
            with pd.ExcelWriter(output, engine='openpyxl') as writer:
                for sheet_name, df in dataframes.items():
                    df.to_excel(writer, sheet_name=sheet_name, index=False)
            
            output.seek(0)
            filename = f"polymarket_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
            
            return {
                "filename": filename,
                "data": output.getvalue().hex(),
                "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            }
        
        else:  # CSV format
            if len(dataframes) == 1:
                df = list(dataframes.values())[0]
                output = io.StringIO()
                df.to_csv(output, index=False)
                filename = f"polymarket_{table}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
                
                return {
                    "filename": filename,
                    "data": output.getvalue(),
                    "content_type": "text/csv"
                }
            else:
                # Multiple tables - return as JSON
                data = {name: df.to_dict('records') for name, df in dataframes.items()}
                return {
                    "filename": f"polymarket_data_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                    "data": json.dumps(data, default=str),
                    "content_type": "application/json"
                }
        
    except Exception as e:
        logger.error("Export failed", error=str(e))
        raise HTTPException(status_code=500, detail="Export failed")

async def cancel_all_orders(db: Session):
    """Background task to cancel all open orders"""
    try:
        orders = db.query(LiquidityOrder).filter(
            LiquidityOrder.status == OrderStatus.OPEN
        ).all()
        
        liquidity_service = LiquidityService(db)
        
        for order in orders:
            try:
                await liquidity_service.cancel_order(order.polymarket_order_id)
                order.status = OrderStatus.CANCELLED
                order.cancelled_at = datetime.now()
            except Exception as e:
                logger.error("Failed to cancel order", order_id=order.id, error=str(e))
        
        db.commit()
        logger.info("All orders cancelled", count=len(orders))
        
    except Exception as e:
        logger.error("Failed to cancel all orders", error=str(e))
        db.rollback()

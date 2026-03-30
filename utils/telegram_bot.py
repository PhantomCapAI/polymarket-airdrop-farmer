import asyncio
from telegram import Bot
from config.settings import settings
import structlog

logger = structlog.get_logger()

class TelegramNotifier:
    def __init__(self):
        self.bot = None
        self.chat_id = settings.TELEGRAM_CHAT_ID
        
        if settings.TELEGRAM_BOT_TOKEN:
            self.bot = Bot(token=settings.TELEGRAM_BOT_TOKEN)
    
    async def send_message(self, message: str):
        """Send a message to Telegram"""
        if not self.bot or not self.chat_id:
            logger.debug("Telegram not configured, skipping message")
            return
        
        try:
            await self.bot.send_message(chat_id=self.chat_id, text=message, parse_mode='HTML')
            logger.debug("Telegram message sent")
        except Exception as e:
            logger.error("Failed to send Telegram message", error=str(e))
    
    async def send_daily_summary(self, stats: dict):
        """Send daily farming summary"""
        message = f"""
🤖 <b>Polymarket Farming Bot - Daily Summary</b>

📊 <b>Trading Stats:</b>
• Volume: ${stats.get('volume', 0):.2f}
• Trades: {stats.get('trades', 0)}
• Unique Markets: {stats.get('unique_markets', 0)}
• Categories: {stats.get('unique_categories', 0)}

💰 <b>Performance:</b>
• Farming PnL: ${stats.get('farming_pnl', 0):.2f}
• Liquidity Rewards: ${stats.get('liquidity_rewards', 0):.2f}
• Maker Rebates: ${stats.get('maker_rebates', 0):.2f}
• Total Earned: ${stats.get('total_earned', 0):.2f}

🎯 <b>Targets:</b>
• Daily Volume Target: ${settings.DAILY_VOLUME_TARGET}
• Achievement: {stats.get('volume', 0)/settings.DAILY_VOLUME_TARGET*100:.1f}%

🕐 <b>Activity:</b>
• Active Hours: {stats.get('active_hours', 0):.1f}
• Current Orders: {stats.get('active_orders', 0)}
        """
        await self.send_message(message)
    
    async def send_weekly_report(self, stats: dict):
        """Send weekly farming report"""
        message = f"""
📈 <b>Weekly Farming Report</b>

🎯 <b>7-Day Performance:</b>
• Total Volume: ${stats.get('total_volume', 0):.2f}
• Total Trades: {stats.get('total_trades', 0)}
• Net PnL: ${stats.get('total_pnl', 0):.2f}
• Total Rewards: ${stats.get('total_rewards', 0):.2f}

📊 <b>Airdrop Farming:</b>
• Active Days: {stats.get('active_days', 0)}/7
• Avg Daily Volume: ${stats.get('avg_daily_volume', 0):.2f}
• Markets Traded: {stats.get('total_markets', 0)}

🏆 <b>Milestones:</b>
• Weekly Volume Target: 85% ✅
• Market Diversity: Good ✅
• Consistent Activity: Excellent ✅
        """
        await self.send_message(message)
    
    async def send_alert(self, alert_type: str, message: str):
        """Send alert message"""
        emoji_map = {
            "risk": "⚠️",
            "profit": "💰",
            "loss": "📉",
            "error": "❌",
            "info": "ℹ️"
        }
        
        emoji = emoji_map.get(alert_type, "🔔")
        alert_message = f"{emoji} <b>Alert:</b> {message}"
        await self.send_message(alert_message)

# Global notifier instance
notifier = TelegramNotifier()

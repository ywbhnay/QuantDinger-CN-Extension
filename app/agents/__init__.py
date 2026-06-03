"""
QuantDinger A 股 AI 分析层外挂中台

本包实现了 A 股特化的 AI 分析链路，与原版 QuantDinger 分析系统完全解耦。

核心组件:
    - cn_decay_gate: 牛顿冷却定律时间衰减网关
    - cn_fundamental_analyst: A 股基本面特化分析师（清洗全球幻觉指标）
    - cn_news_analyst: A 股新闻特化分析师（地缘冲突定向归因）
    - cn_sentiment_analyst: A 股情绪特化分析师（涨停板/炸板率/盘口异动）
    - astock_agent_proxy: A 股代理（自动路由 + 衰减计算）

使用方式::

    from app.agents import create_astock_proxy

    proxy = create_astock_proxy(llm_service, fallback_analyzer=original_analyzer)
    result = proxy.analyze("000001.SZ", "CNStock", analysis_data)
"""

from .cn_decay_gate import CnDecayGateV45, get_decay_gate
from .cn_fundamental_analyst import CnFundamentalAnalyst
from .cn_news_analyst import CnNewsAnalyst
from .cn_sentiment_analyst import CnSentimentAnalyst
from .astock_agent_proxy import AStockAgentProxy, create_astock_proxy, ASTOCK_SYMBOL_PATTERN

# Re-export is_astock_symbol for fast_analysis.py integration
def is_astock_symbol(symbol: str) -> bool:
    """Check if a symbol matches A-Stock format."""
    return bool(ASTOCK_SYMBOL_PATTERN.match(symbol or ""))

__all__ = [
    "CnDecayGateV45",
    "get_decay_gate",
    "CnFundamentalAnalyst",
    "CnNewsAnalyst",
    "CnSentimentAnalyst",
    "AStockAgentProxy",
    "create_astock_proxy",
    "ASTOCK_SYMBOL_PATTERN",
    "is_astock_symbol",
]

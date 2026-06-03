#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AStock Agent Proxy - A 股 AI 分析层外挂代理

核心职能：
    1. 使用正则表达式匹配 6 位数字+.SH|.SZ|.BJ 格式拦截 A 股标的
2. 命中 A 股 → 自动阻断原版编排器，实例化并调用三个中文特化分析师
3. 未命中 → 优雅回退，原样调用 QuantDinger 原生分析师
4. 调用前触发 CnDecayGateV45 牛顿冷却衰减，计算真实时效乘数
5. 将衰减后的分数作为确定性变量喂给 Agent，严禁 LLM 主动权

架构设计：
    调用者 (FastAnalysisService)
        → astock_agent_proxy.analyze()
            → 正则匹配 symbol
                → 是 A 股: 启动 CN 分析链路
                    → CnDecayGateV45 衰减计算
                    → CnFundamentalAnalyst + CnNewsAnalyst + CnSentimentAnalyst
                    → 综合决策
                → 非 A 股: 回退到原版编排器
"""

import re
import json
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Callable

from app.utils.logger import get_logger
from app.services.llm import LLMService

from .cn_decay_gate import CnDecayGateV45, get_decay_gate
from .cn_fundamental_analyst import CnFundamentalAnalyst
from .cn_news_analyst import CnNewsAnalyst
from .cn_sentiment_analyst import CnSentimentAnalyst

logger = get_logger(__name__)


# ============================================================
# A 股 Symbol 正则匹配
# ============================================================

# A 股标准格式: 6 位数字 + . + SH(上海)/SZ(深圳)/BJ(北京)
# 例如: 000001.SZ, 600000.SH, 830000.BJ
ASTOCK_SYMBOL_PATTERN = re.compile(r'^\d{6}\.(SH|SZ|BJ)$')

# 兼容格式（无后缀的 6 位数字，需根据上下文判断）
CN_STOCK_PATTERN_DIGITS = re.compile(r'^\d{6}$')


class AStockAgentProxy:
    """
    A 股 AI 分析层外挂代理。

    职责：
        1. 识别 A 股标的（通过 symbol 正则匹配）
        2. A 股 → 启动中文特化分析链路（3 个分析师 + 时间衰减）
        3. 非 A 股 → 回退到原版编排器
        4. 统一输出 JSON 拓扑结构
    """

    def __init__(
        self,
        llm_service: LLMService,
        fallback_analyzer: Optional[Callable] = None,
    ):
        """
        初始化 A 股代理。

        Args:
            llm_service: LLM 服务实例
            fallback_analyzer: 回退分析器（用于非 A 股标的）
        """
        self.llm_service = llm_service
        self.fallback_analyzer = fallback_analyzer

        # 初始化特化分析师
        self.fundamental_analyst = CnFundamentalAnalyst(llm_service)
        self.news_analyst = CnNewsAnalyst(llm_service)
        self.sentiment_analyst = CnSentimentAnalyst(llm_service)

        # 延迟初始化衰减网关
        self._decay_gate: Optional[CnDecayGateV45] = None

    @property
    def decay_gate(self) -> CnDecayGateV45:
        """获取衰减网关单例。"""
        if self._decay_gate is None:
            self._decay_gate = get_decay_gate()
        return self._decay_gate

    # ---------------------------------------------------------------
    # Symbol Matching
    # ---------------------------------------------------------------

    @staticmethod
    def is_astock_symbol(symbol: str) -> bool:
        """
        判断是否为 A 股标的。

        Args:
            symbol: 股票代码

        Returns:
            True 如果是 A 股格式
        """
        if not symbol:
            return False
        return bool(ASTOCK_SYMBOL_PATTERN.match(symbol))

    @staticmethod
    def parse_symbol(symbol: str) -> Dict[str, str]:
        """
        解析 A 股代码。

        Args:
            symbol: 股票代码（如 '000001.SZ'）

        Returns:
            包含 code 和 exchange 的字典
        """
        match = ASTOCK_SYMBOL_PATTERN.match(symbol)
        if match:
            code, exchange = symbol.split('.')
            return {"code": code, "exchange": exchange, "full": symbol}
        return {"code": symbol, "exchange": "", "full": symbol}

    # ---------------------------------------------------------------
    # Decay Processing
    # ---------------------------------------------------------------

    def apply_decay_to_news(
        self,
        news_items: List[Dict[str, Any]],
        system_time: Optional[datetime] = None,
    ) -> List[Dict[str, Any]]:
        """
        对新闻列表应用牛顿冷却时间衰减。

        Args:
            news_items: 原始新闻列表
            system_time: 系统快照时间

        Returns:
            衰减处理后的新闻列表（含 effective_score 等字段）
        """
        gate = self.decay_gate
        if system_time is not None:
            gate = CnDecayGateV45(current_time=system_time)

        return gate.process_news_batch(list(news_items))

    def apply_decay_to_sentiment(
        self,
        raw_sentiment_score: float,
        event_time: datetime,
        category: str = "default",
        system_time: Optional[datetime] = None,
    ) -> float:
        """
        对情绪分数应用时间衰减。

        Args:
            raw_sentiment_score: 原始情绪分数
            event_time: 事件时间
            category: 事件类别
            system_time: 系统快照时间

        Returns:
            衰减后的有效分数
        """
        gate = self.decay_gate
        if system_time is not None:
            gate = CnDecayGateV45(current_time=system_time)

        decayed = gate.calculate_score_with_decay(
            raw_score=raw_sentiment_score,
            created_at=event_time,
            category=category,
        )
        return gate.apply_freshness_boost(
            decayed_score=decayed,
            created_at=event_time,
            category=category,
        )

    # ---------------------------------------------------------------
    # Composite Analysis (3-analyst pipeline)
    # ---------------------------------------------------------------

    def _run_cn_analysis_pipeline(
        self,
        symbol: str,
        market: str,
        fundamental_data: Dict[str, Any],
        news_items: List[Dict[str, Any]],
        sentiment_data: Dict[str, Any],
        language: str = "zh",
        model: Optional[str] = None,
        system_time: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        A 股三重分析管道：基本面 + 新闻面 + 情绪面（都经过衰减处理）。
        """
        now = system_time or datetime.now(timezone.utc)

        # Step 1: 新闻衰减处理
        decayed_news = self.apply_decay_to_news(news_items, system_time=now)

        # 从 news 中提取已衰减的分数
        news_decay_results = []
        for item in decayed_news:
            news_decay_results.append({
                "decay_multiplier": item.get("decay_multiplier", 1.0),
                "effective_score": item.get("effective_score", 0),
            })

        # Step 2: 并行调用三个分析师
        results = {}

        # 2a. 基本面分析
        try:
            results["fundamental"] = self.fundamental_analyst.analyze(
                fundamental_data=fundamental_data,
                language=language,
                model=model,
            )
        except Exception as e:
            logger.error(f"[Proxy] Fundamental analysis failed: {e}")
            results["fundamental"] = {"decision": "HOLD", "confidence": 50, "summary": "", "error": str(e)}

        # 2b. 新闻面分析（注入衰减结果）
        try:
            results["news"] = self.news_analyst.analyze(
                news_items=decayed_news,
                symbol=symbol,
                language=language,
                model=model,
                system_time=now,
                decay_results=news_decay_results,
            )
        except Exception as e:
            logger.error(f"[Proxy] News analysis failed: {e}")
            results["news"] = {"decision": "HOLD", "confidence": 50, "summary": "", "error": str(e)}

        # 2c. 情绪面分析（注入衰减结果）
        try:
            sentiment_decay = {}
            # 如果有原始情绪分数和时间，进行衰减
            raw_score = sentiment_data.get("raw_sentiment_score")
            event_time = sentiment_data.get("event_time")
            if raw_score is not None and event_time:
                if isinstance(event_time, str):
                    try:
                        event_time = datetime.fromisoformat(event_time.replace("Z", "+00:00"))
                    except (ValueError, TypeError):
                        event_time = now
                sentiment_decay["effective_score"] = self.apply_decay_to_sentiment(
                    raw_sentiment_score=raw_score,
                    event_time=event_time,
                    category=sentiment_data.get("category", "default"),
                    system_time=now,
                )

            results["sentiment"] = self.sentiment_analyst.analyze(
                sentiment_data=sentiment_data,
                symbol=symbol,
                language=language,
                model=model,
                decay_results=sentiment_decay,
            )
        except Exception as e:
            logger.error(f"[Proxy] Sentiment analysis failed: {e}")
            results["sentiment"] = {"decision": "HOLD", "confidence": 50, "summary": "", "error": str(e)}

        # Step 3: 综合决策
        return self._aggregate_decisions(results, symbol, market, decayed_news)

    def _aggregate_decisions(
        self,
        results: Dict[str, Dict[str, Any]],
        symbol: str,
        market: str,
        decayed_news: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        聚合三个分析师的决策，生成最终综合决策。

        决策权重：
        - 基本面: 35%（中长期方向）
        - 新闻面: 30%（短期催化剂）
        - 情绪面: 35%（盘中博弈）
        """
        decisions = []
        for key in ["fundamental", "news", "sentiment"]:
            r = results.get(key, {})
            decisions.append({
                "source": key,
                "decision": r.get("decision", "HOLD"),
                "confidence": r.get("confidence", 50),
                "summary": r.get("summary", ""),
            })

        # 投票机制
        decision_votes = {"BUY": 0, "SELL": 0, "HOLD": 0}
        weighted_scores = {"BUY": 0.0, "SELL": 0.0, "HOLD": 0.0}

        weights = {"fundamental": 0.35, "news": 0.30, "sentiment": 0.35}
        for d in decisions:
            dec = d["decision"]
            conf = d["confidence"] / 100.0
            decision_votes[dec] += 1
            if dec in weights:
                weighted_scores[dec] += weights.get(d["source"], 0.33) * conf

        # 选取得分最高的决策
        final_decision = max(weighted_scores, key=weighted_scores.get)
        final_confidence = int(weighted_scores[final_decision] * 100)

        return {
            "decision": final_decision,
            "confidence": max(10, min(99, final_confidence)),
            "symbol": symbol,
            "market": market,
            "analyses": results,
            "decision_breakdown": decisions,
            "weighted_scores": {k: round(v, 3) for k, v in weighted_scores.items()},
            "is_astock": True,
            "decay_applied": True,
        }

    # ---------------------------------------------------------------
    # Main Entry Point
    # ---------------------------------------------------------------

    def analyze(
        self,
        symbol: str,
        market: str,
        data: Dict[str, Any],
        language: str = "zh",
        model: Optional[str] = None,
        system_time: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        主分析入口 —— 自动路由。

        Args:
            symbol: 股票代码
            market: 市场类型
            data: 分析数据（包含 indicators, news, fundamental, sentiment 等）
            language: 输出语言
            model: 指定 LLM 模型
            system_time: 系统快照时间

        Returns:
            分析结果 JSON
        """
        now = system_time or datetime.now(timezone.utc)

        # Step 1: Symbol 匹配
        if self.is_astock_symbol(symbol):
            logger.info(f"[AStockProxy] Detected A-Stock: {symbol} → CN analysis pipeline")

            # 解析 symbol
            parsed = self.parse_symbol(symbol)

            # 提取各维度数据
            fundamental_data = data.get("fundamental", {})
            fundamental_data["symbol"] = symbol
            fundamental_data["market"] = market

            news_items = data.get("news", [])
            if not isinstance(news_items, list):
                news_items = [news_items] if news_items else []

            sentiment_data = data.get("sentiment", {})
            sentiment_data["symbol"] = symbol
            sentiment_data["market"] = market

            # Step 2: 执行 A 股三重分析（带时间衰减）
            return self._run_cn_analysis_pipeline(
                symbol=symbol,
                market=market,
                fundamental_data=fundamental_data,
                news_items=news_items,
                sentiment_data=sentiment_data,
                language=language,
                model=model,
                system_time=now,
            )

        else:
            # Step 3: 非 A 股 → 回退到原版编排器
            logger.info(f"[AStockProxy] Non-A-Stock: {symbol} → Fallback to native analyzer")

            if self.fallback_analyzer is not None:
                try:
                    return self.fallback_analyzer(
                        symbol=symbol,
                        market=market,
                        data=data,
                        language=language,
                        model=model,
                    )
                except Exception as e:
                    logger.error(f"[AStockProxy] Fallback failed: {e}")

            # 如果无回退分析器，返回默认 HOLD
            return {
                "decision": "HOLD",
                "confidence": 50,
                "symbol": symbol,
                "market": market,
                "is_astock": False,
                "fallback_error": "No fallback analyzer configured",
            }

    # ---------------------------------------------------------------
    # Utility: Get Decay Profile for Debugging
    # ---------------------------------------------------------------

    def get_decay_profile(self, category: str = "default") -> Dict[str, Any]:
        """获取衰减剖面（用于调试）。"""
        return self.decay_gate.get_decay_profile(category)


# Module-level convenience function
def create_astock_proxy(
    llm_service: LLMService,
    fallback_analyzer: Optional[Callable] = None,
) -> AStockAgentProxy:
    """
    创建 A 股代理实例。

    Args:
        llm_service: LLM 服务实例
        fallback_analyzer: 原版编排

    Returns:
        AStockAgentProxy 实例
    """
    return AStockAgentProxy(
        llm_service=llm_service,
        fallback_analyzer=fallback_analyzer,
    )

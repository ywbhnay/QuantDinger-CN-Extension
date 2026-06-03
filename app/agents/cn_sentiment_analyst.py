#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CN Sentiment Analyst - A 股情绪特化分析师

核心职责：
- 注入 stock-sdk MCP 提供的盘面核心情绪指标
- 今日涨停板总数、昨日涨停表现、炸板率
- 22 种盘口异动快讯
- 结合衰减后的情绪分数生成统一的确定性 JSON 拓扑结构

设计原则：
1. A 股情绪是短期最核心的变量，涨停板数量直接反映市场风险偏好
2. 炸板率是情绪拐点的重要先行指标（炸板率>40% 次日大概率分歧）
3. 昨日涨停表现反映打板资金的赚钱效应
4. 盘口异动（22 种类型）捕捉主力资金的实时操作意图

数据血缘：
- stock-sdk: A 股 SDK 提供的实时情绪指标
- MCP Server: stock-sdk 的 Model Context Protocol 封装层
"""

import json
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from app.services.llm import LLMService
from app.utils.logger import get_logger

logger = get_logger(__name__)


# 22 种盘口异动类型定义
PAN_KOU_YI_DONG_TYPES = {
    "rapid_rise": "快速拉升",
    "rapid_fall": "快速下跌",
    "large_buy_order": "大笔买入",
    "large_sell_order": "大笔卖出",
    "limit_up": "涨停",
    "limit_down": "跌停",
    "open_limit_up": "开盘涨停",
    "open_limit_down": "开盘跌停",
    "breaking_resistance": "突破阻力位",
    "breaking_support": "跌破支撑位",
    "volume_spike": "成交量暴增",
    "volume_shrink": "成交量骤减",
    "gap_up": "跳空高开",
    "gap_down": "跳空低开",
    "v_reversal": "V 型反转",
    "inverted_v": "倒 V 型回落",
    "whipsaw": "震荡洗盘",
    "morning_star": "强势整理",
    "dragon_rise": "龙抬头",
    "tail_dive": "尾盘跳水",
    "tail_rally": "尾盘拉升",
    "midday_spike": "盘中异动",
}


class CnSentimentAnalyst:
    """A 股情绪特化分析师。"""

    def __init__(self, llm_service: LLMService):
        self.llm_service = llm_service

    def collect_sentiment_data(
        self,
        symbol: str,
        market: str = "CNStock",
        data_source: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """收集 A 股情绪数据模板。"""
        if data_source is not None:
            return data_source
        return {
            "symbol": symbol,
            "market": market,
            "limit_up_stats": {
                "today_limit_up_count": None,
                "yesterday_limit_up_performance": None,
                "highest_continuous_boards": None,
                "limit_up_sectors": [],
            },
            "limit_break_stats": {
                "break_rate": None,
                "limit_down_count": None,
            },
            "northbound_flow": None,
            "market_breadth": {
                "advancing": None,
                "declining": None,
                "unchanged": None,
            },
            "pan_kou_alerts": [],
        }

    def format_pan_kou_alerts(self, alerts: List[Dict[str, Any]]) -> str:
        """格式化 22 种盘口异动快讯。"""
        if not alerts:
            return "暂无盘口异动快讯"
        lines = []
        for i, alert in enumerate(alerts):
            alert_type = alert.get("type", "unknown")
            type_name = PAN_KOU_YI_DONG_TYPES.get(alert_type, alert_type)
            time_str = alert.get("time", "N/A")
            if isinstance(time_str, datetime):
                time_str = time_str.strftime("%H:%M:%S")
            price = alert.get("price", "N/A")
            volume = alert.get("volume", "N/A")
            description = alert.get("description", "")
            lines.append(f"  {i + 1}. [{time_str}] {type_name}")
            lines.append(f"     价格: {price} | 成交量: {volume}")
            if description:
                lines.append(f"     详情: {description}")
        return "\n".join(lines)

    def build_system_prompt(self) -> str:
        """构建 A 股情绪分析 System Prompt。"""
        return (
            "你是 QuantDinger 的 A 股情绪特化分析师，拥有 20 年中国 A 股市场短线情绪研究经验。\n"
            "你专注于 A 股盘口情绪、涨停板生态和资金博弈分析。\n\n"
            "SENTIMENT ANALYSIS RULES (MUST FOLLOW):\n\n"
            "1. 涨停板生态分析 (情绪第一指标):\n"
            "   - 今日涨停家数反映市场风险偏好: >50=高涨 | 30-50=正常 | <30=低迷\n"
            "   - 昨日涨停今表现：正收益=赚钱效应好，负收益=亏钱效应\n"
            "   - 最高连板数反映龙头赚钱效应和题材持续性\n"
            "2. 炸板率分析 (情绪拐点信号):\n"
            "   - <20%=情绪健康 | 20-40%=分歧加大 | >40%=明显退潮\n"
            "   - 炸板率上升 + 涨停收益下降 = 明确退潮信号\n"
            "3. 盘口异动分析 (主力资金实时意图):\n"
            "   - 快速拉升/大笔买入=主力吸筹 | 快速下跌/大笔卖出=主力出货\n"
            "   - 尾盘拉升/跳水=次日预期重要信号\n"
            "4. 市场宽度：上涨>下跌x2=强势 | 下跌>上涨x2=弱势\n"
            "5. 北向资金：>50亿大幅流入 | <-50亿大幅流出\n"
            "6. 情绪 + 技术面组合判断买卖信号\n"
            "7. 输出确定性 JSON，决策必须明确 (BUY/SELL/HOLD)\n\n"
            "请使用中文回答。输出仅有效 JSON。"
        )

    def build_user_prompt(
        self,
        sentiment_data: Dict[str, Any],
        symbol: str = "N/A",
        decay_results: Optional[Dict[str, float]] = None,
    ) -> str:
        """构建 A 股情绪分析 User Prompt。"""
        limit_stats = sentiment_data.get("limit_up_stats", {})
        break_stats = sentiment_data.get("limit_break_stats", {})
        market_breadth = sentiment_data.get("market_breadth", {})
        pan_kou = sentiment_data.get("pan_kou_alerts", [])
        northbound = sentiment_data.get("northbound_flow")

        today_count = limit_stats.get("today_limit_up_count")
        yesterday_perf = limit_stats.get("yesterday_limit_up_performance")
        highest_boards = limit_stats.get("highest_continuous_boards")
        sectors = limit_stats.get("limit_up_sectors", [])
        break_rate = break_stats.get("break_rate")
        limit_down = break_stats.get("limit_down_count")
        advancing = market_breadth.get("advancing")
        declining = market_breadth.get("declining")

        if northbound is not None:
            nb_dir = "净流入" if northbound > 0 else "净流出"
            nb_text = f"{northbound:+.2f} 元 ({nb_dir})"
        else:
            nb_text = "N/A"

        lines = [
            f"📊 A 股盘面情绪分析请求: {symbol}",
            "",
            "═══════════════════════════════════════════════════════",
            "📈 涨停板生态数据:",
            "═══════════════════════════════════════════════════════",
            f"- 今日涨停家数: {today_count if today_count is not None else 'N/A'} 家",
            f"- 昨日涨停表现: {yesterday_perf if yesterday_perf is not None else 'N/A'}%",
            f"- 最高连板数: {highest_boards if highest_boards is not None else 'N/A'} 连板",
            f"- 涨停集中板块: {', '.join(sectors[:5]) if sectors else 'N/A'}",
            "",
            "═══════════════════════════════════════════════════════",
            " 炸板率统计:",
            "═══════════════════════════════════════════════════════",
            f"- 炸板率: {break_rate if break_rate is not None else 'N/A'}%",
            f"- 跌停家数: {limit_down if limit_down is not None else 'N/A'} 家",
            "",
            "═══════════════════════════════════════════════════════",
            "📊 市场宽度:",
            "═══════════════════════════════════════════════════════",
            f"- 上涨家数: {advancing if advancing is not None else 'N/A'}",
            f"- 下跌家数: {declining if declining is not None else 'N/A'}",
            "",
            "═══════════════════════════════════════════════════════",
            " 北向资金:",
            "═══════════════════════════════════════════════════════",
            f"- 当日净流入: {nb_text}",
            "",
            "═══════════════════════════════════════════════════════",
            "🔔 盘口异动快讯 (22 种类型):",
            "═══════════════════════════════════════════════════════",
            self.format_pan_kou_alerts(pan_kou),
            "",
        ]

        if decay_results:
            effective_score = decay_results.get("effective_score")
            if effective_score is not None:
                lines.append("═══════════════════════════════════════════════════════")
                lines.append("📊 衰减后情绪分数:")
                lines.append("═══════════════════════════════════════════════════════")
                lines.append(f"- 有效情绪分数: {effective_score:.2f} (已应用牛顿冷却衰减)")
                lines.append("")

        lines += [
            "═══════════════════════════════════════════════════════",
            " 分析指令:",
            "═══════════════════════════════════════════════════════",
            "请基于以上盘面情绪数据进行 A 股情绪面分析。",
            "",
            "判断要点:",
            "1. 涨停家数 + 昨日涨停表现 = 市场风险偏好",
            "2. 炸板率 = 情绪拐点信号（>40% 注意退潮风险）",
            "3. 盘口异动 = 主力资金实时意图",
            "4. 市场宽度 = 整体健康度",
            "5. 北向资金 = 外资态度",
            "",
            "输出 JSON:",
            "{",
            '  "decision": "BUY" | "SELL" | "HOLD",',
            '  "confidence": 0-100,',
            '  "summary": "情绪面分析摘要 (2-3 句，中文)",',
            '  "sentiment_analysis": {',
            '    "market_risk_appetite": "市场风险偏好评估",',
            '    "break_rate_signal": "炸板率信号解读",',
            '    "main_force_intention": "主力资金意图分析 (基于盘口异动)",',
            '    "overall_health": "市场整体健康度"',
            '  },',
            '  "key_observations": ["关键观察1", "关键观察2", "关键观察3"],',
            '  "sentiment_score": 0-100,',
            '  "sentiment_trend": "improving" | "deteriorating" | "stable"',
            "}",
        ]
        return "\n".join(lines)

    def analyze(
        self,
        sentiment_data: Dict[str, Any],
        symbol: str = "N/A",
        language: str = "zh",
        model: Optional[str] = None,
        decay_results: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """执行 A 股情绪面分析。"""
        system_prompt = self.build_system_prompt()
        user_prompt = self.build_user_prompt(
            sentiment_data=sentiment_data,
            symbol=symbol,
            decay_results=decay_results,
        )

        logger.info(f"[CnSentimentAnalyst] Analyzing sentiment for {symbol}")

        try:
            result = self.llm_service.safe_call_llm(
                system_prompt,
                user_prompt,
                default_structure={
                    "decision": "HOLD",
                    "confidence": 50,
                    "summary": "",
                    "sentiment_analysis": {},
                    "key_observations": [],
                    "sentiment_score": 50,
                    "sentiment_trend": "stable",
                },
                model=model,
            )
            return result
        except Exception as e:
            logger.error(f"[CnSentimentAnalyst] Analysis failed: {e}")
            return {
                "decision": "HOLD",
                "confidence": 50,
                "summary": f"情绪分析失败: {str(e)}",
                "error": str(e),
            }

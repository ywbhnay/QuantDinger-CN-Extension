#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A 股 AI 分析层外挂中台测试套件

测试范围:
1. CnDecayGateV45 牛顿冷却衰减计算
2. Symbol 正则匹配
3. 代理路由逻辑（A 股 vs 非 A 股）
4. 衰减注入完整性
"""

import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

# 确保能导入 app 模块
import app


# ============================================================
# Test 1: CnDecayGateV45
# ============================================================

class TestCnDecayGateV45(unittest.TestCase):
    """测试牛顿冷却衰减计算。"""

    def setUp(self):
        from app.agents.cn_decay_gate import CnDecayGateV45
        now = datetime(2026, 6, 3, 12, 0, 0, tzinfo=timezone.utc)
        self.gate = CnDecayGateV45(current_time=now)

    def test_fresh_news_no_decay(self):
        """极新鲜的新闻衰减乘数应接近 1.0。"""
        created = datetime(2026, 6, 3, 11, 55, 0, tzinfo=timezone.utc)
        multiplier = self.gate.calculate_decay_multiplier(created, category="breaking_news")
        self.assertGreater(multiplier, 0.90)
        self.assertLessEqual(multiplier, 1.0)

    def test_1_hour_old_decayed(self):
        """1 小时前的 breaking news 应有明显衰减。"""
        created = datetime(2026, 6, 3, 11, 0, 0, tzinfo=timezone.utc)
        multiplier = self.gate.calculate_decay_multiplier(created, category="breaking_news")
        # breaking_news k=0.35, 1h -> exp(-0.35) ≈ 0.70
        self.assertGreater(multiplier, 0.50)
        self.assertLess(multiplier, 0.90)

    def test_24_hour_old_near_floor(self):
        """24 小时前的新闻应接近环境底值。"""
        created = datetime(2026, 6, 2, 12, 0, 0, tzinfo=timezone.utc)
        multiplier = self.gate.calculate_decay_multiplier(created, category="breaking_news")
        self.assertLess(multiplier, 0.10)

    def test_different_categories_different_decay(self):
        """不同类别应有不同衰减速度。"""
        created = datetime(2026, 6, 3, 6, 0, 0, tzinfo=timezone.utc)  # 6h ago

        breaking = self.gate.calculate_decay_multiplier(created, category="breaking_news")
        policy = self.gate.calculate_decay_multiplier(created, category="policy_regulatory")

        # breaking news k=0.35 decays faster than policy k=0.12
        self.assertLess(breaking, policy)

    def test_calculate_score_with_decay(self):
        """分数 × 衰减乘数应正确计算。"""
        created = datetime(2026, 6, 3, 11, 0, 0, tzinfo=timezone.utc)
        decayed = self.gate.calculate_score_with_decay(
            raw_score=80.0,
            created_at=created,
            category="breaking_news",
        )
        multiplier = self.gate.calculate_decay_multiplier(created, "breaking_news")
        expected = 80.0 * multiplier
        self.assertAlmostEqual(decayed, expected, places=4)

    def test_process_news_batch(self):
        """批量处理新闻应注入衰减字段。"""
        news = [
            {
                "title": "Breaking: test",
                "created_at": datetime(2026, 6, 3, 11, 55, 0, tzinfo=timezone.utc),
                "sentiment_score": 0.8,
                "category": "breaking_news",
            },
            {
                "title": "Old news",
                "created_at": datetime(2026, 6, 2, 12, 0, 0, tzinfo=timezone.utc),
                "sentiment_score": 0.5,
                "category": "default",
            },
        ]
        result = self.gate.process_news_batch(news)

        # 检查注入字段
        for item in result:
            self.assertIn("decay_multiplier", item)
            self.assertIn("effective_score", item)
            self.assertIn("decayed_sentiment", item)
            self.assertIn("freshness_boosted", item)

        # 新鲜新闻分数应高，旧新闻分数应低
        self.assertGreater(result[0]["effective_score"], result[1]["effective_score"])

    def test_decay_profile(self):
        """衰减剖面应包含合理数据。"""
        profile = self.gate.get_decay_profile("breaking_news")
        self.assertEqual(profile["category"], "breaking_news")
        self.assertIn("half_life_hours", profile)
        self.assertIn("decay_at", profile)
        self.assertGreater(profile["half_life_hours"], 0)


# ============================================================
# Test 2: Symbol Matching
# ============================================================

class TestSymbolMatching(unittest.TestCase):
    """测试 A 股 Symbol 匹配。"""

    def test_valid_astock_symbols(self):
        valid = [
            "000001.SZ",
            "600000.SH",
            "830000.BJ",
            "300001.SZ",
        ]
        from app.agents.astock_agent_proxy import AStockAgentProxy
        for sym in valid:
            self.assertTrue(AStockAgentProxy.is_astock_symbol(sym),
                          f"{sym} should be A-Stock")

    def test_invalid_symbols(self):
        invalid = [
            "BTC/USDT",
            "AAPL",
            "MSFT",
            "SOL/USD",
            "00001.SZ",      # only 5 digits
            "0000001.SZ",    # 7 digits
            "000001.SS",     # wrong exchange
            "000001",        # no exchange suffix
        ]
        from app.agents.astock_agent_proxy import AStockAgentProxy
        for sym in invalid:
            self.assertFalse(AStockAgentProxy.is_astock_symbol(sym),
                           f"{sym} should NOT be A-Stock")

    def test_parse_symbol(self):
        from app.agents.astock_agent_proxy import AStockAgentProxy
        result = AStockAgentProxy.parse_symbol("000001.SZ")
        self.assertEqual(result["code"], "000001")
        self.assertEqual(result["exchange"], "SZ")
        self.assertEqual(result["full"], "000001.SZ")


# ============================================================
# Test 3: Geopolitical Event Detection
# ============================================================

class TestGeopoliticalDetection(unittest.TestCase):
    """测试地缘冲突检测。"""

    def test_detect_geopolitical(self):
        from app.agents.cn_news_analyst import CnNewsAnalyst
        analyst = CnNewsAnalyst(MagicMock())

        news = [
            {"title": "台海军演紧张升级", "content": "军事部署增加"},
            {"title": "某公司财报发布", "content": "营收增长"},
        ]

        event = analyst.detect_geopolitical_event(news)
        self.assertIsNotNone(event)
        self.assertTrue(event["detected"])

    def test_no_geopolitical(self):
        from app.agents.cn_news_analyst import CnNewsAnalyst
        analyst = CnNewsAnalyst(MagicMock())

        news = [
            {"title": "某公司发布新产品", "content": "技术创新"},
        ]

        event = analyst.detect_geopolitical_event(news)
        self.assertIsNone(event)

    def test_beneficiary_sectors(self):
        from app.agents.cn_news_analyst import CnNewsAnalyst
        analyst = CnNewsAnalyst(MagicMock())

        event = {"matched_keyword": "军事", "title": "台海军事", "raw_item": {}}
        sectors = analyst.get_beneficiary_sectors(event)
        self.assertGreater(len(sectors), 0)

        # 检查受益题材名称
        sector_names = [s["sector"] for s in sectors]
        self.assertIn("军工", sector_names)


# ============================================================
# Test 4: Proxy Routing
# ============================================================

class TestProxyRouting(unittest.TestCase):
    """测试代理路由逻辑。"""

    def _setup_proxy(self):
        mock_llm = MagicMock()
        mock_llm.safe_call_llm.return_value = {
            "decision": "HOLD",
            "confidence": 50,
            "summary": "mock",
        }

        mock_fallback = MagicMock()
        mock_fallback.return_value = {
            "decision": "BUY",
            "confidence": 70,
            "symbol": "TEST",
            "is_astock": False,
        }

        from app.agents.astock_agent_proxy import AStockAgentProxy
        return AStockAgentProxy(mock_llm, fallback_analyzer=mock_fallback), mock_fallback

    def test_astock_route(self):
        proxy, mock_fallback = self._setup_proxy()

        data = {
            "fundamental": {"pe_ratio": 10, "roe": 15},
            "news": [],
            "sentiment": {},
        }

        result = proxy.analyze("000001.SZ", "CNStock", data)
        # 应走 A 股链路，不调用 fallback
        self.assertFalse(mock_fallback.called)
        self.assertTrue(result.get("is_astock"))
        self.assertTrue(result.get("decay_applied"))

    def test_non_astock_fallback(self):
        proxy, mock_fallback = self._setup_proxy()

        data = {
            "fundamental": {},
            "news": [],
            "sentiment": {},
        }

        result = proxy.analyze("BTC/USDT", "Crypto", data)
        # 应回退到 fallback
        self.assertTrue(mock_fallback.called)
        self.assertEqual(result.get("decision"), "BUY")
        self.assertFalse(result.get("is_astock"))


# ============================================================
# Test 5: Pan Kou Formatting
# ============================================================

class TestPanKouFormatting(unittest.TestCase):
    """测试盘口异动格式化。"""

    def test_format_empty(self):
        from app.agents.cn_sentiment_analyst import CnSentimentAnalyst
        analyst = CnSentimentAnalyst(MagicMock())
        result = analyst.format_pan_kou_alerts([])
        self.assertEqual(result, "暂无盘口异动快讯")

    def test_format_alerts(self):
        from app.agents.cn_sentiment_analyst import CnSentimentAnalyst
        analyst = CnSentimentAnalyst(MagicMock())

        alerts = [
            {
                "type": "rapid_rise",
                "time": datetime(2026, 6, 3, 10, 30, 0),
                "price": 52.30,
                "volume": 10000,
                "description": "快速拉升测试",
            }
        ]

        result = analyst.format_pan_kou_alerts(alerts)
        self.assertIn("快速拉升", result)
        self.assertIn("52.3", result)


if __name__ == '__main__':
    unittest.main()

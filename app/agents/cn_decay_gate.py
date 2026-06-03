#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CN Decay Gate V4.5 - Newton's Law of Cooling Time Decay for A-Stock News/Sentiment

Applies Newton's cooling law to calculate time-aware decay multipliers for:
- News freshness (how relevant is the news given how old it is)
- Sentiment score decay (market sentiment cools down over time)
- Flash alert urgency decay

Newton's Law of Cooling Formula:
    f(t) = T_env + (T_0 - T_env) × e^(-k × Δt)

Where:
    Δt    = time elapsed since event creation (in hours)
    T_0   = initial score/value at creation time (1.0 = full relevance)
    T_env = ambient floor value (minimum relevance floor, ~0.05)
    k     = decay coefficient (controls cooling speed)
    f(t)  = decayed multiplier in range [T_env, 1.0]

Version History:
    v4.0 - Initial Newton cooling implementation
    v4.5 - Added news-type-specific k coefficients and flash-boost mechanics
"""

import math
from datetime import datetime, timezone
from typing import Dict, Any, Optional


# ============================================================
# Decay Configurations (per news/signal category)
# ============================================================

# Default ambient floor: minimum relevance any decayed score can reach (5%)
DECAY_AMBIENT_FLOOR = 0.05

# Decay coefficients k (per hour) by category:
# Higher k = faster decay (hot news ages quickly)
# Lower k = slower decay (structural/fundamental news persists)
DECAY_K_BY_CATEGORY = {
    "breaking_news":      0.35,   # Urgent breaking news: ages fast (half-life ~2h)
    "policy_regulatory":  0.12,   # Policy/regulatory: slower decay (half-life ~5.8h)
    "corporate_earnings": 0.08,   # Earnings releases: persists longer (half-life ~8.7h)
    "macro_economic":     0.10,   # Macro data: moderate decay (half-life ~6.9h)
    "geopolitical":       0.15,   # Geopolitical events: medium-fast decay (half-life ~4.6h)
    "market_rumor":       0.50,   # Rumors: very fast decay (half-life ~1.4h)
    "flash_alert":        0.60,   # Flash alerts: ultra-fast decay (half-life ~1.2h)
    "default":            0.20,   # Fallback: moderate decay (half-life ~3.5h)
}

# Special boost configs
FLASH_BOOST_THRESHOLD_MINUTES = 5    # Flash alerts get +0.2 boost if <5min old
BREAKING_NEWS_BOOST_HOURS = 1        # Breaking news gets +0.15 boost if <1h old


class CnDecayGateV45:
    """
    牛顿冷却定律时间衰减网关 —— A 股新闻/情绪真实时效乘数计算器。

    核心逻辑：
        1. 计算 Δt (从事件发生到系统快照的小时数)
        2. 根据事件类别选择衰减系数 k
        3. 应用牛顿冷却公式得到衰减乘数
        4. 可选：对极新鲜的 breaking/flash 事件施加时效强化
        5. 将衰减后的分数作为确定性变量注入 Agent Prompt
    """

    def __init__(self, current_time: Optional[datetime] = None):
        """
        初始化衰减网关。

        Args:
            current_time: 系统快照时间。默认为当前 UTC 时间。
        """
        self.current_time = current_time or datetime.now(timezone.utc)
        self._cache: Dict[str, float] = {}

    # ---------------------------------------------------------------
    # Core Newton Cooling Calculation
    # ---------------------------------------------------------------

    def calculate_decay_multiplier(
        self,
        created_at: datetime,
        category: str = "default",
        initial_score: float = 1.0,
    ) -> float:
        """
        计算牛顿冷却衰减乘数。

        Args:
            created_at: 事件/新闻创建时间
            category:   事件类别（影响衰减系数 k）
            initial_score: 初始分数（默认 1.0 = 满分相关性）

        Returns:
            衰减后的乘数，范围 [DECAY_AMBIENT_FLOOR, initial_score]
        """
        if created_at > self.current_time:
            # 未来时间（可能是时钟错误或测试数据）：返回满分
            return initial_score

        # 计算 Δt (小时)
        delta_hours = (self.current_time - created_at).total_seconds() / 3600.0

        # 获取衰减系数 k
        k = DECAY_K_BY_CATEGORY.get(category, DECAY_K_BY_CATEGORY["default"])

        # 牛顿冷却公式
        # f(t) = T_env + (T_0 - T_env) × e^(-k × Δt)
        decayed = DECAY_AMBIENT_FLOOR + (initial_score - DECAY_AMBIENT_FLOOR) * math.exp(-k * delta_hours)

        # 钳制到合理范围
        decayed = max(DECAY_AMBIENT_FLOOR, min(decayed, initial_score))

        # 缓存
        cache_key = f"{created_at.isoformat()}|{category}|{initial_score}"
        self._cache[cache_key] = decayed

        return decayed

    def calculate_score_with_decay(
        self,
        raw_score: float,
        created_at: datetime,
        category: str = "default",
    ) -> float:
        """
        计算衰减后的实际分数（原始分数 × 衰减乘数）。

        Args:
            raw_score: LLM 或规则引擎产出的原始分数
            created_at: 事件创建时间
            category: 事件类别

        Returns:
            衰减后的确定性分数
        """
        multiplier = self.calculate_decay_multiplier(
            created_at=created_at,
            category=category,
            initial_score=1.0,
        )
        return raw_score * multiplier

    # ---------------------------------------------------------------
    # Special Boost Mechanics
    # ---------------------------------------------------------------

    def apply_freshness_boost(
        self,
        decayed_score: float,
        created_at: datetime,
        category: str = "default",
    ) -> float:
        """
        对极新鲜的高价值事件施加时效强化（突破天花板）。

        Args:
            decayed_score: 已经过牛顿冷却衰减的分数
            created_at: 事件创建时间
            category: 事件类别

        Returns:
            可能经过强化后的分数（最高不超过 1.0）
        """
        delta_minutes = (self.current_time - created_at).total_seconds() / 60.0

        # Breaking news 强化
        if category == "breaking_news" and delta_minutes < BREAKING_NEWS_BOOST_HOURS * 60:
            return min(1.0, decayed_score + 0.15)

        # Flash alert 强化
        if category == "flash_alert" and delta_minutes < FLASH_BOOST_THRESHOLD_MINUTES:
            return min(1.0, decayed_score + 0.20)

        return decayed_score

    # ---------------------------------------------------------------
    # Batch Processing
    # ---------------------------------------------------------------

    def process_news_batch(self, news_items: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
        """
        批量处理新闻列表，为每条新闻注入时效乘数。

        修改输入列表（原地），为每个 item 添加以下字段：
            - decay_multiplier: 牛顿冷却衰减乘数 (0.05 ~ 1.0)
            - decayed_sentiment: 衰减后的情感分数
            - freshness_boost: 是否应用了时效强化 (bool)
            - effective_score: 最终有效分数

        Args:
            news_items: 新闻列表，每条需包含至少 created_at 和 sentiment_score

        Returns:
            增强后的新闻列表（同引用）
        """
        for item in news_items:
            created_at = item.get("created_at")
            if isinstance(created_at, str):
                try:
                    created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                except (ValueError, TypeError):
                    created_at = self.current_time

            if not isinstance(created_at, datetime):
                created_at = self.current_time

            category = item.get("category", item.get("type", "default"))
            raw_score = float(item.get("sentiment_score", item.get("score", 1.0)))

            # Step 1: Newton cooling
            decay_multiplier = self.calculate_decay_multiplier(
                created_at=created_at,
                category=category,
                initial_score=1.0,
            )

            # Step 2: Apply decay to score
            decayed_score = raw_score * decay_multiplier

            # Step 3: Freshness boost
            effective_score = self.apply_freshness_boost(
                decayed_score=decayed_score,
                created_at=created_at,
                category=category,
            )

            # Inject back
            item["decay_multiplier"] = decay_multiplier
            item["decayed_sentiment"] = decayed_score
            item["freshness_boosted"] = effective_score > decayed_score
            item["effective_score"] = effective_score

        return news_items

    # ---------------------------------------------------------------
    # Debug / Inspection
    # ---------------------------------------------------------------

    def get_decay_profile(self, category: str = "default") -> Dict[str, Any]:
        """
        获取指定类别的衰减剖面（用于调试和监控）。

        返回不同时间点的衰减乘数，帮助理解该类别的时效特性。
        """
        k = DECAY_K_BY_CATEGORY.get(category, DECAY_K_BY_CATEGORY["default"])

        profile = {
            "category": category,
            "decay_coefficient_k": k,
            "ambient_floor": DECAY_AMBIENT_FLOOR,
            "half_life_hours": round(math.log(2) / k, 2) if k > 0 else float("inf"),
            "decay_at": {},
        }

        for hours in [0.25, 0.5, 1, 2, 4, 8, 12, 24]:
            multiplier = DECAY_AMBIENT_FLOOR + (1.0 - DECAY_AMBIENT_FLOOR) * math.exp(-k * hours)
            profile["decay_at"][f"{hours}h"] = round(multiplier, 4)

        return profile

    def clear_cache(self):
        """清除内部缓存。"""
        self._cache.clear()


# Module-level singleton for convenience
_default_gate: Optional[CnDecayGateV45] = None


def get_decay_gate(current_time: Optional[datetime] = None) -> CnDecayGateV45:
    """
    获取全局衰减网关单例。

    Args:
        current_time: 自定义系统快照时间（测试用）

    Returns:
        CnDecayGateV45 实例
    """
    global _default_gate
    if _default_gate is None or (current_time is not None):
        _default_gate = CnDecayGateV45(current_time=current_time)
    return _default_gate

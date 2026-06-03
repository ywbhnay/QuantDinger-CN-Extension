#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CN News Analyst - A 股新闻特化分析师

核心职责：
- 注入数据时效声明级联时间戳（系统快照时间、行情源推送时间、快讯缓存时间）
- 锁死地缘冲突打分权重逻辑：严禁一刀切扣分做空
- 地缘事件发生时，按军工、农业、自主可控（半导体）等正面受益题材定向归因推演

设计原则：
1. 数据时效透明度：明确标注每条新闻的采集时间链，让 LLM 理解信息陈旧度
2. 地缘冲突差异化处理：
   - 传统逻辑：地缘冲突 = 风险厌恶 → 减仓/卖出
   - A 股逻辑：地缘冲突 = 结构性机会 → 军工、农业、自主可控板块受益
   - 必须按受益题材定向分析，不能一刀切
3. 新闻分类权重：政策新闻 > 地缘新闻 > 财报新闻 > 行业新闻 > 市场传闻

数据血缘：
- 系统快照时间: Agent 调用时刻 (UTC)
- 行情源推送时间: 从行情接口获取时间戳
- 快讯缓存时间: Redis/fast analysis 缓存的时间戳
"""

import json
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from app.services.llm import LLMService
from app.utils.logger import get_logger

logger = get_logger(__name__)


# ============================================================
# A 股地缘冲突受益题材映射表
# ============================================================

GEOPOLITICAL_BENEFICIARY_SECTORS = {
    "military": {
        "name": "军工",
        "keywords": [
            "军工", "国防", "航空航", "兵器", "船舶", "导弹", "雷达",
            "战斗机", "军舰", "陆军装", "航天科", "航空科", "兵器科",
            "中航", "中国兵", "中船", "航天科工", "中国船舶",
        ],
        "logic": "地缘军事冲突直接刺激军工订单和国防预算预期，军工板块是 A 股最典型的地缘受益板块",
    },
    "agriculture": {
        "name": "农业",
        "keywords": [
            "农业", "种业", "粮", "化肥", "农机", "农产品", "粮食安",
            "大豆", "玉米", "小麦", "水稻", "农药", "饲料",
        ],
        "logic": "地缘冲突往往扰乱全球供应链，粮食安全和农产品涨价预期推升农业板块",
    },
    "semiconductor": {
        "name": "自主可控/半导体",
        "keywords": [
            "芯片", "半导", "自主可", "国产替", "信创", "软",
            "操作系", "数据库", "服务器", "EDA", "光刻", "封装测",
            "海光", "中芯", "华大九", "北方华", "中微",
        ],
        "logic": "地缘冲突加剧技术封锁预期，加速国产替代逻辑，半导体和信创是长期受益方向",
    },
    "energy": {
        "name": "能源/贵金属",
        "keywords": [
            "石油", "天然", "煤炭", "稀土", "黄金", "白银", "有色",
            "能源安", "储", "核电", "光伏",
        ],
        "logic": "地缘冲突推升能源和贵金属避险需求，但需区分短期炒作和长期逻辑",
    },
    "cyber": {
        "name": "网络安全",
        "keywords": [
            "网络安", "信息安全", "密码", "加密", "防火墙", "入侵检",
            "奇安信", "启明星", "深信", "绿盟",
        ],
        "logic": "地缘冲突往往伴随网络战预期，网络安全是防御性受益方向",
    },
}


class CnNewsAnalyst:
    """
    A 股新闻特化分析师。

    职责：
        1. 处理带有数据时效级联时间戳的新闻数据
        2. 对地缘冲突事件进行定向归因分析（军工、农业、自主可控）
        3. 调用 LLM 生成新闻面分析
        4. 返回结构化 JSON 分析结果
    """

    def __init__(self, llm_service: LLMService):
        """
        初始化新闻分析师。

        Args:
            llm_service: LLM 服务实例
        """
        self.llm_service = llm_service

    # ---------------------------------------------------------------
    # Timestamp Cascade Formatting
    # ---------------------------------------------------------------

    def format_timestamp_cascade(
        self,
        news_item: Dict[str, Any],
        system_time: Optional[datetime] = None,
    ) -> str:
        """
        为新闻生成数据时效声明级联时间戳。

        时间链：
            系统快照时间 (Agent 调用时刻)
            → 行情源推送时间 (行情接口)
            → 快讯缓存时间 (Redis 缓存)
            → 原始发布时间 (新闻源头)

        Args:
            news_item: 新闻数据项
            system_time: 系统快照时间

        Returns:
            格式化的时效声明字符串
        """
        now = system_time or datetime.now(timezone.utc)
        lines = []

        # 1. 系统快照时间
        lines.append(f"【系统快照时间】{now.strftime('%Y-%m-%d %H:%M:%S UTC')}")

        # 2. 行情源推送时间
        market_feed_time = news_item.get("market_feed_time")
        if market_feed_time:
            if isinstance(market_feed_time, str):
                market_feed_time = market_feed_time[:19]
            lines.append(f"【行情源推送时间】{market_feed_time}")

        # 3. 快讯缓存时间
        cache_time = news_item.get("cache_time")
        if cache_time:
            if isinstance(cache_time, str):
                cache_time = cache_time[:19]
            lines.append(f"【快讯缓存时间】{cache_time}")

        # 4. 原始发布时间
        published_at = news_item.get("published_at")
        if published_at:
            if isinstance(published_at, str):
                published_at = published_at[:19]
            lines.append(f"【原始发布时间】{published_at}")

        return " | ".join(lines)

    # ---------------------------------------------------------------
    # Geopolitical Event Detection & Attribution
    # ---------------------------------------------------------------

    def detect_geopolitical_event(self, news_items: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """
        检测新闻列表中是否包含地缘冲突事件。

        Args:
            news_items: 新闻列表

        Returns:
            如果检测到地缘事件，返回事件详情；否则返回 None
        """
        conflict_keywords = [
            "冲突", "战争", "制裁", "军演", "导弹", "军事", "地缘",
            "台海", "南海", "钓鱼岛", "乌克兰", "中", "美", "俄",
            "北约", "朝鲜", "伊朗", "以色列", "巴以",
        ]

        for item in news_items:
            title = item.get("title", "")
            content = item.get("content", "")
            combined = f"{title} {content}".lower()

            for keyword in conflict_keywords:
                if keyword in combined:
                    return {
                        "detected": True,
                        "matched_keyword": keyword,
                        "title": item.get("title"),
                        "category": item.get("category", "geopolitical"),
                        "raw_item": item,
                    }

        return None

    def get_beneficiary_sectors(self, event: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
        """
        根据地缘事件类型，返回受益题材列表。

        Args:
            event: 检测到的地缘事件

        Returns:
            受益题材列表（按相关性排序）
        """
        if event is None:
            return []

        matched_keyword = event.get("matched_keyword", "").lower()
        sectors = []

        for sector_key, sector_info in GEOPOLITICAL_BENEFICIARY_SECTORS.items():
            # 计算关键词匹配度
            match_count = sum(
                1 for kw in sector_info["keywords"]
                if kw in event.get("title", "") + event.get("raw_item", {}).get("content", "")
            )

            # 通用地缘事件默认所有板块都有受益预期
            if match_count > 0 or any(
                gk in matched_keyword
                for gk in ["冲突", "战争", "军演", "导弹", "军事"]
            ):
                sectors.append({
                    "sector": sector_info["name"],
                    "logic": sector_info["logic"],
                    "keywords": sector_info["keywords"],
                })

        # 按匹配程度排序
        if sectors:
            sectors.sort(key=lambda s: -len(s["keywords"]))

        return sectors

    # ---------------------------------------------------------------
    # Prompt Construction
    # ---------------------------------------------------------------

    def build_system_prompt(self) -> str:
        """
        构建 A 股新闻分析 System Prompt。

        核心规则：
        1. 数据时效透明度：明确标注新闻时间链
        2. 地缘冲突定向归因：严禁一刀切扣分，必须分析受益题材
        """
        return """你是 QuantDinger 的 A 股新闻特化分析师，拥有 20 年中国 A 股市场研究经验。
你专注于 A 股新闻面分析，能够准确把握政策导向和地缘博弈逻辑。

🎯 NEWS ANALYSIS RULES (MUST FOLLOW):

1. ** 数据时效优先原则**:
   - 每条新闻都标注了数据时效声明级联时间戳
   - 系统快照时间 > 行情源推送时间 > 快讯缓存时间 > 原始发布时间
   - 越接近系统快照时间的新闻越具有时效价值
   - 超过 24 小时的新闻时效性大幅下降，仅供参考

2. ** 地缘冲突定向归因（铁律，绝不违反）**:
   - 当检测到地缘军事冲突事件时，严禁"一刀切"扣分或做空
   - 必须按以下受益题材进行定向归因推演：
     a) 军工板块：国防预算预期上升，订单加速，是 A 股最典型的地缘受益板块
     b) 农业板块：供应链扰动导致粮食安全和农产品涨价预期
     c) 自主可控/半导体：技术封锁预期加速国产替代逻辑
     d) 能源/贵金属：避险需求推升能源和贵金属
     e) 网络安全：地缘冲突伴随网络战预期
   - 如果标的属于上述受益题材，地缘事件可能构成利好而非利空
   - 只有当标的完全不属于任何受益题材时，地缘事件才作为整体风险厌恶信号

3. ** 新闻分类权重**:
   - 政策新闻 (最高权): 监管政策、IPO 政策、减持规则、印花税等直接驱动 A 股
   - 地缘新闻 (中高权): 按受益题材定向分析，不一刀切
   - 财报新闻 (中权): 业绩超预期或不及预期
   - 行业轮动 (中权): 板块热点和概念炒作
   - 市场传闻 (低权): 未经证实的消息需打折处理

4. ** 输出要求**:
   - 决策必须明确
   - 注明数据时效性
   - 地缘事件必须说明受益题材逻辑
   - 输出确定

请使用中文回答。输出仅有效 JSON，不要包含任何额外文字。"""

    def build_user_prompt(
        self,
        news_items: List[Dict[str, Any]],
        symbol: str = "N/A",
        system_time: Optional[datetime] = None,
        decay_results: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """
        构建 A 股新闻分析 User Prompt。

        Args:
            news_items: 新闻列表
            symbol: 股票代码
            system_time: 系统快照时间
            decay_results: 经过牛顿冷却衰减处理后的新闻（含 effective_score）

        Returns:
            格式化后的 User Prompt
        """
        now = system_time or datetime.now(timezone.utc)

        # 检测地缘事件
        geo_event = self.detect_geopolitical_event(news_items)
        beneficiary_sectors = self.get_beneficiary_sectors(geo_event)

        lines = []
        lines.append(f"📰 A 股新闻面分析请求: {symbol}")
        lines.append("")
        lines.append(f"═══════════════════════════════════════════════════════")
        lines.append(f"🕐 系统快照时间: {now.strftime('%Y-%m-%d %H:%M:%S UTC')}")
        lines.append(f"═══════════════════════════════════════════════════════")
        lines.append("")

        # 地缘事件特别提示
        if geo_event:
            lines.append("⚠️【地缘冲突事件检测到】")
            lines.append(f"  触发关键词: {geo_event['matched_keyword']}")
            lines.append(f"  新闻标题: {geo_event['title']}")
            lines.append("")
            lines.append("️ 重要：地缘事件不等同于利空！请按以下受益题材分析：")
            for s in beneficiary_sectors:
                lines.append(f"  - {s['sector']}: {s['logic']}")
            lines.append("")
            lines.append("判断当前标的是否属于上述受益题材，若属于则可能构成利好。")
            lines.append("若不属任何受益题材，则作为整体风险厌恶信号处理。")
            lines.append("")

        lines.append(f"═══════════════════════════════════════════════════════")
        lines.append(f"📋 新闻列表 (共 {len(news_items)} 条):")
        lines.append(f"═══════════════════════════════════════════════════════")
        lines.append("")

        for i, item in enumerate(news_items):
            # 时效声明
            time_cascade = self.format_timestamp_cascade(item, system_time)
            lines.append(f"--- 新闻 #{i + 1} ---")
            lines.append(f"【数据时效声明】{time_cascade}")

            # 时效乘数（来自衰减网关）
            if decay_results and i < len(decay_results):
                dr = decay_results[i]
                decay_mult = dr.get("decay_multiplier", 1.0)
                eff_score = dr.get("effective_score", 0)
                lines.append(f"【时效乘数】{decay_mult:.3f} | 【有效分数】{eff_score:.2f}")

            lines.append(f"标题: {item.get('title', 'N/A')}")
            lines.append(f"类别: {item.get('category', item.get('type', 'news'))} ")
            if item.get('source'):
                lines.append(f"来源: {item['source']}")
            if item.get('content'):
                content_preview = item['content'][:150] + ("..." if len(item['content']) > 150 else "")
                lines.append(f"内容: {content_preview}")
            lines.append("")

        lines.append(f"═══════════════════════════════════════════════════════")
        lines.append(f"📋 分析指令:")
        lines.append(f"═══════════════════════════════════════════════════════")
        lines.append("")
        lines.append("请基于以上新闻（注意时效性）进行 A 股新闻面分析。")
        lines.append("关键要点：")
        lines.append("1. 优先关注时效最新的政策新闻和地缘新闻")
        lines.append("2. 如果存在地缘冲突，必须判断标的是否属于受益题材")
        lines.append("3. 结合时效乘数判断每条新闻的实际影响力")
        lines.append("4. 新闻面可能与技术面背离，需独立判断")
        lines.append("")
        lines.append("输出以下 JSON：")
        lines.append("{")
        lines.append('  "decision": "BUY" | "SELL" | "HOLD",')
        lines.append('  "confidence": 0-100,')
        lines.append('  "summary": "新闻面分析摘要 (2-3 句，中文)",')
        lines.append('  "news_analysis": {')
        lines.append('    "most_impactful": "最有影响力的新闻及其时效分析",')
        lines.append('    "geopolitical_attribution": "地缘事件受益题材归因（如有）或 N/A",')
        lines.append('    "policy_impact": "政策面影响分析",')
        lines.append('    "time_sensitivity_note": "整体数据时效评估"')
        lines.append('  },')
        lines.append('  "key_events": ["关键事件1", "关键事件2", "关键事件3"],')
        lines.append('  "news_sentiment_score": 0-100,')
        lines.append('  "is_geopolitical_beneficiary": true | false | null')
        lines.append("}")

        return "\n".join(lines)

    # ---------------------------------------------------------------
    # Entry Point
    # ---------------------------------------------------------------

    def analyze(
        self,
        news_items: List[Dict[str, Any]],
        symbol: str = "N/A",
        language: str = "zh",
        model: Optional[str] = None,
        system_time: Optional[datetime] = None,
        decay_results: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        执行 A 股新闻面分析。

        Args:
            news_items: 新闻列表
            symbol: 股票代码
            language: 输出语言
            model: 指定 LLM 模型
            system_time: 系统快照时间
            decay_results: 牛顿冷却衰减处理后的新闻数据

        Returns:
            分析结果 JSON
        """
        system_prompt = self.build_system_prompt()
        user_prompt = self.build_user_prompt(
            news_items=news_items,
            symbol=symbol,
            system_time=system_time,
            decay_results=decay_results,
        )

        logger.info(f"[CnNewsAnalyst] Analyzing news for {symbol} ({len(news_items)} items)")

        try:
            result = self.llm_service.safe_call_llm(
                system_prompt,
                user_prompt,
                default_structure={
                    "decision": "HOLD",
                    "confidence": 50,
                    "summary": "",
                    "news_analysis": {},
                    "key_events": [],
                    "news_sentiment_score": 50,
                    "is_geopolitical_beneficiary": None,
                },
                model=model,
            )
            return result
        except Exception as e:
            logger.error(f"[CnNewsAnalyst] Analysis failed: {e}")
            return {
                "decision": "HOLD",
                "confidence": 50,
                "summary": f"新闻分析失败: {str(e)}",
                "error": str(e),
            }

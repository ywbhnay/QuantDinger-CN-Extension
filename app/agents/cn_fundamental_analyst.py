#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CN Fundamental Analyst - A 股基本面特化分析师

核心职责：
- 彻底从 Prompt 中清洗掉 DXY、VIX、美债等全球幻觉指标
- 显式注入 A 股本土生态数据：北向资金、Shibor、上证指数变动
- 生成符合 A 股投资逻辑的基本面分析 Prompt

设计原则：
1. A 股是政策驱动型市场，宏观框架应聚焦国内流动性与监管导向
2. 北向资金是外资情绪的晴雨表，对 A 股短期走势有显著指示作用
3. Shibor (Shanghai Interbank Offered Rate) 反映国内资金面松紧
4. 上证指数本身的市场情绪比外部宏观指标更具参考价值

数据血缘：
- 北向资金: Tushare daily_moneyflow / north_moneyflow
- Shibor: Tushare shibor / 央行网站
- 上证指数: 行情源实时推送
- 财务数据: Tushare fina_indicator / balancesheet
"""

import json
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from app.services.llm import LLMService
from app.utils.logger import get_logger

logger = get_logger(__name__)


# ============================================================
# A 股幻觉指标黑名单（必须从 Prompt 中清除）
# ============================================================

HALLUCINATION_INDICATORS = [
    "DXY",                    # 美元指数 - 对 A 股非直接相关
    "VIX",                    # 恐慌指数 - 主要针对美股
    "US Treasury Yield",      # 美债收益率 - 传导链路太长
    "TNX",                    # 10 年期美债收益率
    "Federal Funds Rate",     # 联邦基金利率
    "S&P 500",               # 标普 500 - 不应作为 A 股分析基准
    "Nasdaq",                # 纳斯达克
    "Dow Jones",             # 道琼斯
    "Russell 2000",          # 罗素 2000
    "Bloomberg Commodity",   # 彭博商品指数
    "CRB Index",             # 商品研究局指数
]


class CnFundamentalAnalyst:
    """
    A 股基本面特化分析师。

    职责：
        1. 收集 A 股特有基本面数据（北向资金、Shibor、上证指数、财务指标）
        2. 构建纯 A 股语境的 Prompt（清除全球幻觉指标）
        3. 调用 LLM 生成基本面分析
        4. 返回结构化 JSON 分析结果
    """

    def __init__(self, llm_service: LLMService):
        """
        初始化基本面分析师。

        Args:
            llm_service: LLM 服务实例（用于调用大模型）
        """
        self.llm_service = llm_service
        self._lang_instruction = self._get_language_instruction("zh")

    def _get_language_instruction(self, lang: str = "zh") -> str:
        """获取语言指令。"""
        if lang == "en":
            return "Please respond in English."
        elif lang == "jp":
            return "Please respond in Japanese."
        return "请使用中文回答。"

    # ---------------------------------------------------------------
    # Data Collection (to be injected by mediator)
    # ---------------------------------------------------------------

    def collect_fundamental_data(
        self,
        symbol: str,
        market: str = "CNStock",
        data_source: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        收集 A 股特化基本面数据。

        该方法接收来自 astock_mediator 或其他数据中介的数据源，
        如果 data_source 为 None，则返回数据收集请求模板（由上游填充）。

        Args:
            symbol: 股票代码（如 '000001.SZ', '600000.SH'）
            market: 市场类型（应为 'CNStock'）
            data_source: 预填充的数据源（可选）

        Returns:
            基本面数据字典
        """
        if data_source is not None:
            return data_source

        # 返回数据请求模板 - 上游需填充以下字段
        return {
            "symbol": symbol,
            "market": market,
            "cn_macro": {
                "northbound_flow": None,        # 北向资金当日净流入（亿元）
                "shibor_3m": None,              # Shibor 3M 利率 (%)
                "sse_index_change": None,       # 上证指数当日变动比例 (%)
            },
            "financials": {
                "pe_ratio": None,               # 市盈率 (TTM)
                "pb_ratio": None,               # 市净率
                "roe": None,                    # 净资产收益率 (%)
                "revenue_growth": None,         # 营收同比增长 (%)
                "net_profit_growth": None,      # 净利润同比增长 (%)
                "debt_to_asset": None,          # 资产负债率 (%)
            },
            "company_info": {
                "name": None,
                "industry": None,
                "concept_tags": [],             # 概念题材标签
            },
        }

    # ---------------------------------------------------------------
    # Anti-Hallucination: Prompt Cleaning
    # ---------------------------------------------------------------

    def _clean_global_hallucinations(self, prompt_text: str) -> str:
        """
        从 Prompt 中清除全球幻觉指标引用。

        Args:
            prompt_text: 原始 Prompt 文本

        Returns:
            清洗后的 Prompt 文本
        """
        cleaned = prompt_text
        for indicator in HALLUCINATION_INDICATORS:
            # 移除完整句子引用
            cleaned = cleaned.replace(indicator, "")
        # 清理多余空行
        lines = [line.strip() for line in cleaned.split('\n') if line.strip()]
        return '\n'.join(lines)

    # ---------------------------------------------------------------
    # Prompt Construction
    # ---------------------------------------------------------------

    def build_system_prompt(self) -> str:
        """
        构建 A 股基本面分析 System Prompt。

        核心规则：
        1. 彻底排除 DXY、VIX、美债等全球幻觉指标
        2. 聚焦 A 股特有的宏观框架（流动性、政策、北向资金）
        3. 输出确定性 JSON 拓扑结构
        """
        return """你是 QuantDinger 的 A 股基本面特化分析师，拥有 20 年中国 A 股市场研究经验。
你专注于 A 股基本面分析，以数据为驱动，保持保守和客观。

🎯 FUNDAMENTAL ANALYSIS RULES (MUST FOLLOW):

1. **A 股宏观框架 (仅聚焦国内)**:
   - 北向资金当日净流入（亿元）：>0 表示外资看好，<0 表示外资流出，是短期重要风向标
   - Shibor 3M 拆借利率：反映国内银行间资金面，利率上升 = 流动性收紧 = 利空股市
   - 上证指数当日变动比例：整个 A 股市场的基准情绪指标
   - 货币政策（LPR、MLF、降准降息预期）：直接影响市场流动性预期
   - 监管政策（IPO、减持、印花税）：政策面是 A 股最核心的驱动因素

2. ** 严禁分析以下全球指标（与 A 股关联度极低）**:
   - DXY (美元指数)、VIX (恐慌指数)、美债收益率 (TNX/US10Y)
   - 标普 500、纳斯达克、道琼斯等美股指数
   - 联邦基金利率、美联储议息
   - 这些外部指标对 A 股的传导链路太长，不应作为直接分析依据

3. **财务分析优先级**:
   - ROE > 净利润增速 > 营收增速 > 资产负债率 > 现金流
   - 市盈率对比同行业分位更有意义（绝对 PE 值参考性有限）
   - 概念题材和行业轮动在 A 股比基本估值更重要

4. **输出要求**:
   - 决策必须明确（BUY/SELL/HOLD），不要模棱两可
   - 置信度与基本面支撑匹配
   - 所有分析必须基于提供的数据，不得臆造

请使用中文回答。输出仅有效 JSON，不要包含其他文字。"""

    def build_user_prompt(self, fundamental_data: Dict[str, Any]) -> str:
        """
        构建 A 股基本面分析 User Prompt。

        Args:
            fundamental_data: 基本面数据（来自 collect_fundamental_data）

        Returns:
            格式化后的 User Prompt
        """
        symbol = fundamental_data.get("symbol", "N/A")
        company = fundamental_data.get("company_info", {})
        cn_macro = fundamental_data.get("cn_macro", {})
        financials = fundamental_data.get("financials", {})

        # 北向资金
        northbound = cn_macro.get("northbound_flow")
        if northbound is not None:
            nb_direction = "净流入" if northbound > 0 else "净流出"
            nb_text = f"{northbound:.2f} 亿元 ({nb_direction})"
        else:
            nb_text = "暂无数据"

        # Shibor
        shibor = cn_macro.get("shibor_3m")
        if shibor is not None:
            shibor_interpretation = "偏高 (流动性收紧)" if shibor > 2.8 else "偏低 (流动性宽松)" if shibor < 2.0 else "中性"
            shibor_text = f"{shibor:.4f}% ({shibor_interpretation})"
        else:
            shibor_text = "暂无数据"

        # 上证指数
        sse_change = cn_macro.get("sse_index_change")
        if sse_change is not None:
            sse_direction = "上涨" if sse_change > 0 else "下跌"
            sse_text = f"{sse_change:+.2f}% ({sse_direction})"
        else:
            sse_text = "暂无数据"

        user_prompt = f"""📊 A 股基本面分析请求: {symbol}

═══════════════════════════════════════════════════════
️  A 股本土宏观环境 (核心决策依据):
═══════════════════════════════════════════════════════

- 北向资金当日净流入: {nb_text}
  → 外资对 A 股的态度风向标

- Shibor 3M 拆借利率: {shibor_text}
  → 国内银行间资金面松紧度

- 上证指数当日变动: {sse_text}
  → 整个 A 股市场的基准情绪

═══════════════════════════════════════════════════════
💼 公司基本信息:
═══════════════════════════════════════════════════════

- 公司名称: {company.get('name', 'N/A')}
- 所属行业: {company.get('industry', 'N/A')}
- 概念题材: {', '.join(company.get('concept_tags', ['N/A'])[:5]) if company.get('concept_tags') else 'N/A'}

═══════════════════════════════════════════════════════
 财务指标:
═══════════════════════════════════════════════════════

- 市盈率 (PE-TTM): {financials.get('pe_ratio', 'N/A')}
- 市净率 (PB): {financials.get('pb_ratio', 'N/A')}
- 净资产收益率 (ROE): {financials.get('roe', 'N/A')}%
- 营收同比增长: {financials.get('revenue_growth', 'N/A')}%
- 净利润同比增长: {financials.get('net_profit_growth', 'N/A')}%
- 资产负债率: {financials.get('debt_to_asset', 'N/A')}%

═══════════════════════════════════════════════════════
📋 分析指令:

请基于以上 A 股基本面数据进行投资决策分析，输出 JSON 格式结果。

️  关键原则:
1. 必须参考北向资金和 Shibor 判断国内资金面
2. 上证指数反映市场整体情绪，需结合判断
3. 行业轮动和概念题材在 A 股中比估值更重要
4. 不要参考任何全球宏观指标（DXY、VIX、美债等）

输出格式:
{{
  "decision": "BUY" | "SELL" | "HOLD",
  "confidence": 0-100,
  "summary": "基本面分析摘要 (2-3 句，中文)",
  "fundamental_analysis": {{
    "macro_environment": "A 股宏观环境分析 (北向资金、Shibor、上证指数)",
    "financial_health": "公司财务健康状况分析",
    "sector_position": "行业地位与概念题材分析"
  }},
  "key_factors": ["关键因素1", "关键因素2", "关键因素3"],
  "risks": ["主要风险1", "主要风险2"],
  "fundamental_score": 0-100,
  "northbound_impact": "positive" | "negative" | "neutral",
  "liquidity_impact": "positive" | "negative" | "neutral"
}}"""

        return user_prompt

    # ---------------------------------------------------------------
    # Entry Point
    # ---------------------------------------------------------------

    def analyze(
        self,
        fundamental_data: Dict[str, Any],
        language: str = "zh",
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        执行 A 股基本面分析。

        Args:
            fundamental_data: 基本面数据
            language: 输出语言 (zh/en/jp)
            model: 指定 LLM 模型（可选）

        Returns:
            分析结果 JSON
        """
        system_prompt = self.build_system_prompt()
        user_prompt = self.build_user_prompt(fundamental_data)

        # 清洗可能的幻觉指标残留
        system_prompt = self._clean_global_hallucinations(system_prompt)
        user_prompt = self._clean_global_hallucinations(user_prompt)

        logger.info(f"[CnFundamentalAnalyst] Analyzing {fundamental_data.get('symbol')}")

        try:
            result = self.llm_service.safe_call_llm(
                system_prompt,
                user_prompt,
                default_structure={
                    "decision": "HOLD",
                    "confidence": 50,
                    "summary": "",
                    "fundamental_analysis": {},
                    "key_factors": [],
                    "risks": [],
                    "fundamental_score": 50,
                    "northbound_impact": "neutral",
                    "liquidity_impact": "neutral",
                },
                model=model,
            )
            return result
        except Exception as e:
            logger.error(f"[CnFundamentalAnalyst] Analysis failed: {e}")
            return {
                "decision": "HOLD",
                "confidence": 50,
                "summary": f"基本面分析失败: {str(e)}",
                "error": str(e),
            }

# QuantDinger CN Extension

**Specialized A-Stock AI Analysis Middleware for QuantDinger.**

This module is a specialized "Plugin/Extension" designed to solve common LLM hallucinations and multi-modal conflicts when analyzing the A-Stock market (Shanghai/Shenzhen/Beijing).

## Features

-   **Anti-Hallucination**: Cleans global indicators (DXY, VIX, US Treasury) that are irrelevant to A-Stocks.
-   **A-Stock Specific Data**: Injects Northbound capital, Shibor rates, and index sentiment.
-   **Time Decay (Newton's Law of Cooling)**: Calculates real-time "validity multipliers" for news and sentiment.
-   **Geopolitical Attribution**: Prevents "panic selling" bias; correctly analyzes beneficiaries (Military, Agriculture, Tech).
-   **Sentiment Analysis**: Incorporates limit-up/limit-down stats, break rates, and 22 types of order flow anomalies.

## Quick Start

1.  **Copy** the `app/agents/` folder into your QuantDinger backend `app/agents/` directory.
2.  **Integration**: The `FastAnalysisService` in `fast_analysis.py` is already modified to automatically route A-Stock symbols (e.g., `000001.SZ`) to this plugin.

## Core Structure

-   `app/agents/cn_decay_gate.py`: Newton's Law of Cooling time decay gateway.
-   `app/agents/cn_fundamental_analyst.py`: Fundamental analyst (cleaned of global noise).
-   `app/agents/cn_news_analyst.py`: News analyst with timestamp cascades and geopolitical logic.
-   `app/agents/cn_sentiment_analyst.py`: Sentiment analyst using limit-up/break-rate signals.
-   `app/agents/astock_agent_proxy.py`: The proxy router that connects everything.

## License

MIT

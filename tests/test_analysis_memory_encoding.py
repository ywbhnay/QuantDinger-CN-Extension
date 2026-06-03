"""
测试 analysis_memory 模块的中文字符存储功能
"""
import unittest
from unittest.mock import patch, MagicMock
from app.services.analysis_memory import AnalysisMemory


class TestAnalysisMemoryEncoding(unittest.TestCase):
    """测试 AnalysisMemory 的中文字符编码处理"""

    def test_store_chinese_summary(self):
        """测试存储包含中文的 summary"""
        mock_db = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.lastrowid = 123
        
        with patch('app.services.analysis_memory.get_db_connection') as mock_get_conn:
            mock_conn_context = MagicMock()
            mock_conn_context.__enter__ = MagicMock(return_value=mock_db)
            mock_conn_context.__exit__ = MagicMock(return_value=False)
            mock_get_conn.return_value = mock_conn_context
            mock_db.cursor.return_value = mock_cursor
            
            memory = AnalysisMemory()
            
            test_result = {
                "market": "A股",
                "symbol": "300261",
                "decision": "HOLD",
                "confidence": 56,
                "summary": "信号明确，建议持有观察",
                "reasons": [
                    {"factor": "MACD", "signal": "买入"},
                    {"factor": "均线", "signal": "多头"}
                ],
                "scores": {"consensus_score": 33.10},
                "indicators": {
                    "macd": {"signal": "买入"},
                    "rsi": {"value": 65}
                },
                "consensus": {
                    "consensus_score": 33.10,
                    "consensus_abs": 33.10,
                    "agreement_ratio": 0.25,
                    "quality_multiplier": 1.0
                },
                "market_data": {"current_price": 52.30}
            }
            
            memory_id = memory.store(test_result, user_id=1)
            
            self.assertIsNotNone(memory_id)
            self.assertTrue(mock_cursor.execute.called)

    def test_create_pending_task_with_chinese(self):
        """测试创建 pending 任务（包含中文描述）"""
        mock_db = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.lastrowid = 456
        
        with patch('app.services.analysis_memory.get_db_connection') as mock_get_conn:
            mock_conn_context = MagicMock()
            mock_conn_context.__enter__ = MagicMock(return_value=mock_db)
            mock_conn_context.__exit__ = MagicMock(return_value=False)
            mock_get_conn.return_value = mock_conn_context
            mock_db.cursor.return_value = mock_cursor
            
            memory = AnalysisMemory()
            
            memory_id = memory.create_pending_task(
                market="A股",
                symbol="600519",
                language="zh",
                model="gpt-4",
                timeframe="1D",
                user_id=1
            )
            
            self.assertIsNotNone(memory_id)

    def test_finalize_pending_task_with_chinese(self):
        """测试更新 pending 任务为完成状态（包含中文）"""
        mock_db = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.rowcount = 1
        
        with patch('app.services.analysis_memory.get_db_connection') as mock_get_conn:
            mock_conn_context = MagicMock()
            mock_conn_context.__enter__ = MagicMock(return_value=mock_db)
            mock_conn_context.__exit__ = MagicMock(return_value=False)
            mock_get_conn.return_value = mock_conn_context
            mock_db.cursor.return_value = mock_cursor
            
            memory = AnalysisMemory()
            
            final_result = {
                "decision": "BUY",
                "confidence": 75,
                "summary": "强烈买入信号",
                "reasons": [{"factor": "成交量", "signal": "放大"}],
                "scores": {"consensus_score": 78.5},
                "indicators": {"macd": {"signal": "买入"}},
                "consensus": {
                    "consensus_score": 78.5,
                    "consensus_abs": 78.5,
                    "agreement_ratio": 0.85,
                    "quality_multiplier": 1.2
                },
                "market_data": {"current_price": 1800.0}
            }
            
            success = memory.finalize_pending_task(456, final_result)
            
            self.assertTrue(success)

    def test_ensure_table_with_missing_columns(self):
        """测试表结构缺失列时的修复"""
        mock_db = MagicMock()
        mock_cursor = MagicMock()
        
        with patch('app.services.analysis_memory.get_db_connection') as mock_get_conn:
            mock_conn_context = MagicMock()
            mock_conn_context.__enter__ = MagicMock(return_value=mock_db)
            mock_conn_context.__exit__ = MagicMock(return_value=False)
            mock_get_conn.return_value = mock_conn_context
            mock_db.cursor.return_value = mock_cursor
            
            memory = AnalysisMemory()
            
            self.assertTrue(mock_cursor.execute.called)


if __name__ == '__main__':
    unittest.main()

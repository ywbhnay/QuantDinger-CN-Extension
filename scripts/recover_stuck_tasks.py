#!/usr/bin/env python3
"""
恢复卡死的分析任务脚本

用于修复因 PostgreSQL 编码问题而卡在 "processing" 状态的分析任务。

使用方法:
    python3 scripts/recover_stuck_tasks.py [--dry-run] [--timeout-minutes 10]

参数:
    --dry-run             仅显示将要修复的任务，不实际执行
    --timeout-minutes N   任务超时时间（分钟），默认 10 分钟
"""

import sys
import os
import argparse
from datetime import datetime, timedelta

# 添加项目路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.utils.db import get_db_connection
from app.utils.logger import get_logger

logger = get_logger(__name__)


def get_stuck_tasks(db_conn, timeout_minutes: int):
    """
    获取卡住的任务列表
    
    Args:
        db_conn: 数据库连接
        timeout_minutes: 超时时间（分钟）
        
    Returns:
        卡住的任务列表
    """
    cursor = db_conn.cursor()
    cursor.execute("""
        SELECT id, market, symbol, decision, confidence, 
               created_at, task_status, task_error, summary
        FROM qd_analysis_memory
        WHERE task_status = 'processing'
          AND created_at < NOW() - (%s || ' minutes')::interval
        ORDER BY created_at ASC
    """, (timeout_minutes,))
    
    tasks = cursor.fetchall() or []
    cursor.close()
    return tasks


def recover_tasks(db_conn, tasks, dry_run: bool = False):
    """
    恢复卡住的任务
    
    Args:
        db_conn: 数据库连接
        tasks: 任务列表
        dry_run: 是否仅模拟运行
        
    Returns:
        成功恢复的任务数量
    """
    recovered = 0
    cursor = db_conn.cursor()
    
    for task in tasks:
        task_id = task['id']
        market = task['market']
        symbol = task['symbol']
        created_at = task['created_at']
        
        if dry_run:
            logger.info(f"[DRY RUN] 将恢复任务 #{task_id}: {market}:{symbol} (创建于 {created_at})")
            recovered += 1
            continue
        
        try:
            # 将任务标记为失败
            cursor.execute("""
                UPDATE qd_analysis_memory
                SET task_status = 'failed',
                    task_error = 'Analysis timed out - task stuck in processing state',
                    summary = '分析超时 - 任务卡在处理状态',
                    updated_at = NOW()
                WHERE id = %s
            """, (task_id,))
            
            if cursor.rowcount > 0:
                logger.info(f"已恢复任务 #{task_id}: {market}:{symbol} (创建于 {created_at})")
                recovered += 1
            else:
                logger.warning(f"任务 #{task_id} 未找到或无法更新")
                
        except Exception as e:
            logger.error(f"恢复任务 #{task_id} 失败: {e}")
    
    if not dry_run:
        db_conn.commit()
    
    cursor.close()
    return recovered


def fix_database_encoding(db_conn):
    """
    尝试修复数据库编码问题
    
    这会设置客户端编码为 UTF8，并尝试转换相关列
    """
    cursor = db_conn.cursor()
    
    try:
        # 设置客户端编码
        cursor.execute("SET client_encoding TO 'UTF8';")
        logger.info("已设置客户端编码为 UTF8")
        
        # 检查数据库编码
        cursor.execute("SELECT pg_encoding_to_char(encoding) FROM pg_database WHERE datname = current_database();")
        result = cursor.fetchone()
        if result:
            encoding = result.get('pg_encoding_to_char') if isinstance(result, dict) else result[0]
            logger.info(f"当前数据库编码: {encoding}")
            
            if encoding and encoding.upper() not in ('UTF8', 'UTF-8'):
                logger.warning(f"数据库使用 {encoding} 编码，可能导致中文存储问题")
                logger.warning("建议重建数据库并使用 UTF8 编码")
        
        db_conn.commit()
        
    except Exception as e:
        logger.error(f"修复数据库编码失败: {e}")
        if not getattr(db_conn, 'closed', False):
            try:
                db_conn.rollback()
            except Exception:
                pass
    finally:
        cursor.close()


def main():
    parser = argparse.ArgumentParser(description='恢复卡死的分析任务')
    parser.add_argument('--dry-run', action='store_true',
                        help='仅显示将要修复的任务，不实际执行')
    parser.add_argument('--timeout-minutes', type=int, default=10,
                        help='任务超时时间（分钟），默认 10 分钟')
    parser.add_argument('--fix-encoding', action='store_true',
                        help='同时尝试修复数据库编码问题')
    
    args = parser.parse_args()
    
    logger.info("=" * 60)
    logger.info("卡死任务恢复脚本")
    logger.info("=" * 60)
    logger.info(f"超时时间: {args.timeout_minutes} 分钟")
    logger.info(f"模式: {'DRY RUN' if args.dry_run else '实际执行'}")
    logger.info("")
    
    try:
        with get_db_connection() as db:
            # 如果需要，修复编码
            if args.fix_encoding:
                logger.info("正在修复数据库编码...")
                fix_database_encoding(db)
                logger.info("")
            
            # 获取卡住的任务
            logger.info(f"查询创建于 {args.timeout_minutes} 分钟前且状态为 'processing' 的任务...")
            tasks = get_stuck_tasks(db, args.timeout_minutes)
            
            if not tasks:
                logger.info("未发现卡住的任务 ✓")
                return 0
            
            logger.info(f"发现 {len(tasks)} 个卡住的任务:")
            for task in tasks:
                logger.info(f"  - #{task['id']}: {task['market']}:{task['symbol']} "
                          f"(创建于 {task['created_at']})")
            logger.info("")
            
            # 恢复任务
            if args.dry_run:
                recover_tasks(db, tasks, dry_run=True)
            else:
                logger.info("开始恢复任务...")
                recovered = recover_tasks(db, tasks, dry_run=False)
                logger.info(f"\n成功恢复 {recovered}/{len(tasks)} 个任务")
            
            return 0
            
    except Exception as e:
        logger.error(f"执行失败: {e}", exc_info=True)
        return 1


if __name__ == '__main__':
    sys.exit(main())

"""
Redis缓存客户端封装

提供统一的缓存操作接口。

功能说明：
1. set: 设置缓存（支持字典和列表自动JSON序列化）
2. get: 获取缓存（自动JSON反序列化）
3. delete: 删除缓存
4. exists: 检查缓存是否存在

配置来源：
- REDIS_HOST: Redis服务器地址
- REDIS_PORT: Redis端口
- REDIS_DB: Redis数据库编号

使用方式：
from app.common.cache.redis_client import redis_client

redis_client.set("key", {"data": "value"})
value = redis_client.get("key")
"""

import redis
from typing import Optional, Any
import json
from app.core.config import settings


class RedisClient:
    """Redis客户端封装"""
    
    def __init__(self):
        """
        初始化Redis客户端
        
        配置：
        - host: REDIS_HOST环境变量，默认localhost
        - port: REDIS_PORT环境变量，默认6379
        - db: REDIS_DB环境变量，默认0
        - decode_responses: 自动解码为字符串
        """
        self.client = redis.Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            db=settings.REDIS_DB,
            decode_responses=True
        )

    def set(self, key: str, value: Any, expire: int = 3600) -> bool:
        """
        设置缓存
        
        参数：
        - key: 缓存键
        - value: 缓存值（支持基本类型、字典、列表）
        - expire: 过期时间（秒），默认1小时
        
        返回：
        - bool: 设置是否成功
        
        注意：
        - 字典和列表会自动JSON序列化
        """
        try:
            if isinstance(value, (dict, list)):
                value = json.dumps(value)
            return self.client.setex(key, expire, value)
        except Exception as e:
            print(f"Redis设置失败: {e}")
            return False

    def get(self, key: str) -> Optional[Any]:
        """
        获取缓存
        
        参数：
        - key: 缓存键
        
        返回：
        - Optional[Any]: 缓存值（自动JSON反序列化）
        
        注意：
        - 如果值是JSON格式，自动反序列化为字典或列表
        - 如果键不存在，返回None
        """
        try:
            value = self.client.get(key)
            if value is None:
                return None
            
            # 尝试JSON反序列化
            try:
                return json.loads(value)
            except (TypeError, json.JSONDecodeError):
                # 不是JSON格式，直接返回原始值
                return value
        except Exception as e:
            print(f"Redis获取失败: {e}")
            return None

    def delete(self, key: str) -> bool:
        """
        删除缓存
        
        参数：
        - key: 缓存键
        
        返回：
        - bool: 删除是否成功
        """
        try:
            return self.client.delete(key) > 0
        except Exception as e:
            print(f"Redis删除失败: {e}")
            return False

    def exists(self, key: str) -> bool:
        """
        检查缓存是否存在
        
        参数：
        - key: 缓存键
        
        返回：
        - bool: 缓存是否存在
        """
        try:
            return self.client.exists(key) > 0
        except Exception as e:
            print(f"Redis检查失败: {e}")
            return False


# 创建全局唯一的Redis实例
redis_client = RedisClient()

__all__ = ["redis_client"]

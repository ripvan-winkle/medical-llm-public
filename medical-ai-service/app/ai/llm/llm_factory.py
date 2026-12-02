"""
LLM工厂类

根据配置创建对应的LLM实例。

扩展规则：
1. 在ai/llm/impl/下添加新的LLM实现类
2. 在create_llm方法中添加新的provider分支
3. 实现类必须继承BaseLLM抽象基类

支持的提供商：
- qwen: 通义千问（已实现）
- deepseek: 深度求索（待实现）
- openai: OpenAI API（待实现）
"""

from typing import Dict
from app.ai.core.base_llm import BaseLLM


class LLMFactory:
    """大模型工厂类，根据配置创建对应的LLM实例"""
    
    @staticmethod
    def create_llm(provider: str, config: Dict) -> BaseLLM:
        """
        创建LLM实例
        
        参数：
        - provider: 大模型提供商，支持 qwen, deepseek, openai
        - config: 配置字典，包含 api_key, model 等
        
        返回：
        - BaseLLM: 创建的LLM实例
        
        异常：
        - ValueError: 如果provider不支持
        
        配置示例：
        {
            "api_key": "your-api-key",
            "model": "qwen3-32b",
            "temperature": 0.1,
            "max_tokens": 2048
        }
        """
        if provider.lower() == "qwen":
            from app.ai.llm.impl.qwen_llm import QwenLLM

            return QwenLLM(
                api_key=config["api_key"],
                model=config["model"],
                temperature=config.get("temperature", 0.1),
                max_tokens=config.get("max_tokens", 2048)
            )
        elif provider.lower() == "deepseek":
            from app.ai.llm.impl.deepseek_llm import DeepSeekLLM

            return DeepSeekLLM(
                api_key=config["api_key"],
                base_url=config.get("base_url", "https://api.deepseek.com"),
                model=config["model"],
                temperature=config.get("temperature", 0.1),
                max_tokens=config.get("max_tokens", 2048),
                timeout=config.get("timeout"),
                max_retries=config.get("max_retries", 1),
            )
        else:
            raise ValueError(f"不支持的大模型提供商: {provider}")

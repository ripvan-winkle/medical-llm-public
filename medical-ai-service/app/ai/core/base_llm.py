from abc import ABC, abstractmethod
from typing import List, Dict, AsyncGenerator

class BaseLLM(ABC):
    """所有大模型的抽象基类"""
    
    @abstractmethod
    def __init__(self, api_key:str, model:str, **kwargs):
        # 初始化 llm
        self.api_key = api_key
        self.model = model
        self.temperature = kwargs.get('temperature', 0.1)
        self.max_tokens = kwargs.get('max_tokens', 2048)
    
    @abstractmethod
    def chat(self, messages: List[Dict], **kwargs) -> str:
        """同步聊天"""
        pass
    
    @abstractmethod
    async def achat(self, messages: List[Dict], **kwargs) -> str:
        """异步聊天"""
        pass
    
    @abstractmethod
    def stream_chat(self, messages: List[Dict], **kwargs) -> AsyncGenerator[str, None]:
        """流式聊天"""
        pass

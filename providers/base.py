from abc import ABC, abstractmethod
from typing import List, Dict, Any

class TranscriptProvider(ABC):
    @abstractmethod
    async def fetch(self, video_id: str, language: str) -> List[Dict[str, Any]]:
        """
        Fetch the transcript for a given video_id.
        Returns a list of dictionaries with at least:
        - text: str
        - start: float
        - duration: float
        """
        pass

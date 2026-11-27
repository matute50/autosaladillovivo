from datetime import datetime

class CycleDetector:
    def __init__(self, start_time: datetime, articles: list):
        self.start_time = start_time
        self.articles = articles
    
    def should_skip_cycle(self) -> bool:
        """Check if the cycle should be skipped (e.g., no articles to process)"""
        return len(self.articles) == 0
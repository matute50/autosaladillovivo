from datetime import datetime, timedelta
from typing import List

class Article:
    def __init__(self, id: int, last_published: datetime):
        self.id = id
        self.last_published = last_published

def filter_articles(articles: List[Article]) -> List[Article]:
    """Filter out stale articles - only keep articles published within the last 30 days"""
    now = datetime.now()
    thirty_days_ago = now - timedelta(days=30)
    
    return [article for article in articles if article.last_published >= thirty_days_ago]
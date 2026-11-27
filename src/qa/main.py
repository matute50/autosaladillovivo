from src.qa.filters import Article, filter_articles

def process_articles(articles: List[Article]) -> List[Article]:
    """Process articles by filtering out stale ones"""
    return filter_articles(articles)
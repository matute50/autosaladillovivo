import sys
sys.path.insert(0, '.')

from src.qa.filters import Article, filter_articles
from datetime import datetime, timedelta

def test_filter_articles():
    # Create test articles
    recent_article = Article(id=1, last_published=datetime.now() - timedelta(days=1))
    stale_article = Article(id=2, last_published=datetime.now() - timedelta(days=31))
    
    # Should only have the recent article
    filtered = filter_articles([recent_article, stale_article])
    assert len(filtered) == 1
    assert filtered[0].id == 1
    
    print("Test passed!")

if __name__ == "__main__":
    test_filter_articles()
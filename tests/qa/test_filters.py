import pytest
from datetime import datetime, timedelta
from src.qa.filters import Article, filter_articles

def test_stale_article_filtering():
    # Create a stale article (published more than 30 days ago)
    stale_date = datetime.now() - timedelta(days=31)
    stale_article = Article(id=1003, last_published=stale_date)
    
    # Create a recent article (published within the last 30 days)
    recent_date = datetime.now() - timedelta(days=5)
    recent_article = Article(id=1004, last_published=recent_date)
    
    # Filter the articles
    filtered = filter_articles([stale_article, recent_article])
    
    # The stale article should not be in the filtered list
    assert stale_article.id not in [a.id for a in filtered]
    
    # The recent article should be in the filtered list
    assert recent_article.id in [a.id for a in filtered]
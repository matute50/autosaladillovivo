from src.qa.filters import Article, filter_articles
from datetime import datetime, timedelta

def main():
    # Create test articles
    recent_article = Article(id=1, last_published=datetime.now() - timedelta(days=1))
    stale_article = Article(id=2, last_published=datetime.now() - timedelta(days=31))
    
    # Test filtering
    filtered = filter_articles([recent_article, stale_article])
    
    # Should only have the recent article
    assert len(filtered) == 1
    assert filtered[0].id == 1
    
    print("Filtering successful!")

if __name__ == "__main__":
    main()
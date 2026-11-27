import pytest
from unittest.mock import Mock

def test_rewriter_validation():
    # Create a mock article
    article = Mock()
    article.title = "This is a very long title that exceeds the 12 word limit"
    article.body = "Short body"
    
    # Create a mock rewritten content
    rewritten = "This is a very long title that exceeds the 12 word limit and has other issues too"
    
    # Import the validator
    from src.ai_rewriter.validator import RewriterValidator
    
    # Create an instance
    validator = RewriterValidator()
    
    # Validate the content
    result = validator.validate(rewritten, article)
    
    # Should detect title length issue
    assert result['title_length_ok'] == False
    assert result['body_length_ok'] == True
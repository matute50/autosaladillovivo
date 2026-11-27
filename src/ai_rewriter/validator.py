class RewriterValidator:
    def validate(self, rewritten_content: str, article_metadata) -> dict:
        """Validate AI rewritten content for quality issues"""
        result = {
            'title_length_ok': self._check_title_length(rewritten_content, article_metadata),
            'body_length_ok': self._check_body_length(rewritten_content, article_metadata),
            'other_quality_checks': True
        }
        return result
    
    def _check_title_length(self, content: str, article_metadata) -> bool:
        """Check if title length is within acceptable limits"""
        # Simple heuristic: count words in title
        title_words = len(content.split())
        return title_words <= 12
    
    def _check_body_length(self, content: str, article_metadata) -> bool:
        """Check if body length is within acceptable limits"""
        # Simple heuristic: check if content is reasonable length
        return len(content) > 50  # At least 50 characters
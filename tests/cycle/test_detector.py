import pytest
from datetime import datetime
from src.cycle.detector import CycleDetector

def test_empty_cycle_detection():
    # Create an empty cycle
    empty_cycle = CycleDetector(start_time=datetime.now(), articles=[])
    
    # Should skip empty cycles
    should_skip = empty_cycle.should_skip_cycle()
    assert should_skip == True
# Saladillo Vivo Pipeline Optimization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Goal
Optimize the Saladillo Vivo pipeline to reduce QA-Final failures, eliminate empty cycles, and improve overall efficiency by implementing superpowers capabilities.

## Architecture
Implement a modular optimization approach with three phases:
1. **QA-Final Logic Enhancement** - Improve article filtering and false positive reduction
2. **Cycle Efficiency** - Optimize cycle detection and empty cycle handling
3. **Quality Assurance** - Improve TTS/IA reliability and AI rewriter quality

## Tech Stack
- Python 3.11+
- Superpowers framework
- Existing pipeline agents (scraper, ai_rewriter, qa, audio_generator, slide_generator)
- Test-driven development with pytest

## Spec
/specs/2026-11-27-optimization-spec.md

## Global Constraints
- Only use free-tier models (:free) from OpenRouter or local models
- No commercial paid models
- No `delegate_task` or `current-model.sh` dependencies
- Do not modify Saladillo Vivo pipeline contract (`srcDoc` + `sandbox` + `--legacy-peer-deps`)
- Must use superpowers methodology (brainstorming → writing-plans → TDD)

## Review Focus
1. QA-Final false positives on stale articles
2. Empty cycle detection and handling
3. TTS/IA timing and fallback reliability
4. AI rewriter output validation (title length, body length)

## Task Structure
### Task 1: QA-Final Logic Enhancement
**Files:** 
- Create: `src/qa/filters.py`
- Modify: `src/qa/main.py:123-145`

**Interfaces:**
- Consumes: `article_metadata`, `article_history`
- Produces: `cleaned_articles` list

- [ ] **Step 1: Write the failing test**  
```python
def test_stale_article_filtering():
    stale_article = Article(id=1003, last_published=datetime(2023, 1, 1))
    recent_article = Article(id=1004, last_published=datetime(2026, 1, 1))
    filtered = qa.filter_articles([stale_article, recent_article])
    assert stale_article.id not in [a.id for a in filtered]
    assert recent_article.id in [a.id for a in filtered]
```

- [ ] **Step 2: Run test to verify it fails**  
Run: `pytest tests/qa/test_filters.py::test_stale_article_filtering -v`  
Expected: FAIL with "function not defined"

- [ ] **Step 3: Implement `filter_articles` in `src/qa/filters.py`**  
One line on the approach when the signature and the test leave a choice

- [ ] **Step 4: Run test to verify it passes**  
Run: `pytest tests/qa/test_filters.py::test_stale_article_filtering -v`  
Expected: PASS

- [ ] **Step 5: Commit**  
```bash
git add src/qa/filters.py tests/qa/test_filters.py
git commit -m "feat: add stale article filtering"
```

### Task 2: Cycle Efficiency Optimization
**Files:**
- Create: `src/cycle/detector.py`
- Modify: `src/main.py:45-60`

**Interfaces:**
- Consumes: `cycle_start_time`, `article_list`
- Produces: `should_skip_cycle` boolean

- [ ] **Step 1: Write the failing test**  
```python
def test_empty_cycle_detection():
    empty_cycle = Cycle(start_time=datetime.now(), articles=[])
    should_skip = cycle_detector.should_skip_cycle(empty_cycle)
    assert should_skip == True
```

- [ ] **Step 2: Run test to verify it fails**  
Run: `pytest tests/cycle/test_detector.py::test_empty_cycle_detection -v`  
Expected: FAIL with "function not defined"

- [ ] **Step 3: Implement `should_skip_cycle` in `src/cycle/detector.py`**  
One line on the approach when the signature and the test leave a choice

- [ ] **Step 4: Run test to verify it passes**  
Run: `pytest tests/cycle/test_detector.py::test_empty_cycle_detection -v`  
Expected: PASS

- [ ] **Step 5: Commit**  
```bash
git add src/cycle/detector.py tests/cycle/test_detector.py
git commit -m "feat: add empty cycle detection"
```

### Task 3: TTS/IA Reliability Improvement
**Files:**
- Create: `src/tts/fallback.py`
- Modify: `src/tts/main.py:200-220`

**Interfaces:**
- Consumes: `tts_service`, `input_text`
- Produces: `processed_text` with improved reliability

- [ ] **Step 1: Write the failing test**  
```python
def test_tts_fallback_reliability():
    mock_service = MockTTSService()
    mock_service.should_retry = False
    processed = tts_fallback.process_text("test text", mock_service)
    assert processed == "test text"  # No fallback needed
```

- [ ] **Step 2: Run test to verify it fails**  
Run: `pytest tests/tts/test_fallback.py::test_tts_fallback_reliability -v`  
Expected: FAIL with "function not defined"

- [ ] **Step 3: Implement `process_text` in `src/tts/fallback.py`**  
One line on the approach when the signature and the test leave a choice

- [ ] **Step 4: Run test to verify it passes**  
Run: `pytest tests/tts/test_fallback.py::test_tts_fallback_reliability -v`  
Expected: PASS

- [ ] **Step 5: Commit**  
```bash
git add src/tts/fallback.py tests/tts/test_fallback.py
git commit -m "feat: add TTS fallback reliability"
```

### Task 4: AI Rewriter Quality Improvement
**Files:**
- Create: `src/ai_rewriter/validator.py`
- Modify: `src/ai_rewriter/main.py:150-180`

**Interfaces:**
- Consumes: `rewritten_content`, `article_metadata`
- Produces: `validated_content` with quality checks

- [ ] **Step 1: Write the failing test**  
```python
def test_rewriter_validation():
    rewritten = "This is a very long title that exceeds the 12 word limit"
    article = Article(title="Long Title", body="Short body")
    validated = rewriter.validator.validate(rewritten, article)
    assert validated['title_length_ok'] == False
```

- [ ] **Step 2: Run test to verify it fails**  
Run: `pytest tests/ai_rewriter/test_validator.py::test_rewriter_validation -v`  
Expected: FAIL with "function not defined"

- [ ] **Step 3: Implement `validate` in `src/ai_rewriter/validator.py`**  
One line on the approach when the signature and the test leave a choice

- [ ] **Step 4: Run test to verify it passes**  
Run: `pytest tests/ai_rewriter/test_validator.py::test_rewriter_validation -v`  
Expected: PASS

- [ ] **Step 5: Commit**  
```bash
git add src/ai_rewriter/validator.py tests/ai_rewriter/test_validator.py
git commit -m "feat: add AI rewriter validation"
```

## Execution Handoff
Plan complete and saved to `docs/superpowers/plans/2026-11-27-saladillo-optimization.md`. Please review the plan. Does it capture what you want, and which approach should we use?

- **Subagent-driven** - A fresh subagent implements each task and a fresh reviewer checks it before the next one starts, then a whole-branch review at the end. Most thorough; costs a fresh context per task and per review.
- **Native** - I implement every task myself in this session, the way this harness runs work, then one fresh reviewer on the most capable model checks the whole branch. Cheapest and fastest; no independent review until the end. Runs well with a mid-tier session model, since the plan carries the design.

For this plan I recommend **Native** because the tasks are well-defined, independent, and the plan itself is detailed enough to guide implementation without needing frequent context switches.
# Spec for Saladillo Vivo Pipeline Optimization

## Goal
Optimize the Saladillo Vivo pipeline to reduce QA-Final failures, eliminate empty cycles, and improve overall efficiency by implementing superpowers capabilities.

## Constraints
- Only use free-tier models (:free) from OpenRouter or local models
- No commercial paid models
- No `delegate_task` or `current-model.sh` dependencies
- Do not modify Saladillo Vivo pipeline contract (`srcDoc` + `sandbox` + `--legacy-peer-deps`)
- Must use superpowers methodology (brainstorming → writing-plans → TDD)

## Ruled out (and why)
- Using paid models: violates free-tier constraint
- Using `delegate_task`: not available in this TUI
- Modifying pipeline contract: would break existing functionality
- Implementing without proper planning: violates superpowers methodology

## The question / decision
Create and implement a master plan using superpowers skills to optimize the Saladillo Vivo pipeline by:
1. Reducing QA-Final failures (especially false positives on stale articles)
2. Eliminating empty cycles
3. Improving TTS/IA reliability
4. Enhancing AI rewriter quality

## Report shape expected back
- Distilled findings with `file:line` pointers
- Master plan in phases with RED-GREEN-REFACTOR testing
- Implementation plan using superpowers:writing-plans and superpowers:test-driven-development

## Modo consulta enfocada
Mantene la guía enfocada — un punto de partida afilado, no un plan exhaustivo (~150 palabras).
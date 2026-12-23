# Skills Index

All available skills in this kit, organized by category.

---

## Domain-Driven Design
> Patterns from "Implementing Domain-Driven Design" — Vaughn Vernon (2013)

| Skill | Description |
|---|---|
| `/ddd-guide` | Choose the right DDD pattern for your current design problem |
| `/ddd-ubiquitous-language` | Build and enforce shared domain vocabulary between code and domain experts |
| `/ddd-bounded-context` | Define explicit model boundaries and map integration relationships between contexts |
| `/ddd-aggregate` | Model aggregate roots, enforce invariants, and maintain transactional consistency |
| `/ddd-entity-value-object` | Distinguish entities from value objects and model each correctly |
| `/ddd-repository` | Implement collection-like persistence interfaces for aggregate roots |
| `/ddd-factory` | Encapsulate complex aggregate and domain object creation in factories |
| `/ddd-services` | Distinguish domain services from application services and place logic correctly |
| `/ddd-domain-event` | Model, publish, and handle domain events for cross-aggregate communication |
| `/ddd-event-sourcing` | Implement event sourcing — storing aggregate state as an immutable event log |
| `/ddd-cqrs` | Separate read models from write models using CQRS |
| `/ddd-saga` | Implement long-running processes and cross-aggregate workflows with sagas |
| `/ddd-anti-corruption-layer` | Protect your domain model from external or legacy system concepts via translation |
| `/ddd-specification` | Encapsulate business rules and query criteria as composable specification objects |
| `/ddd-modules` | Organize domain code into cohesive modules that reflect the Ubiquitous Language |
| `/ddd-context-map` | Document integration relationships between bounded contexts using Context Map patterns |

---

## Clean Architecture
> Patterns from "Clean Architecture" — Robert C. Martin (2017)

| Skill | Description |
|---|---|
| `/ca-guide` | Choose the right Clean Architecture pattern for your current design problem |
| `/ca-solid` | Review and apply SOLID principles to classes and modules |
| `/ca-component-cohesion` | Apply REP, CCP, and CRP to design cohesive components and packages |
| `/ca-component-coupling` | Apply ADP, SDP, and SAP to manage dependencies between components |
| `/ca-dependency-rule` | Enforce the Clean Architecture dependency rule across all layers |
| `/ca-screaming-architecture` | Ensure folder and module structure reveals domain intent, not framework choices |
| `/ca-use-case` | Implement use cases as interactors with explicit input and output ports |
| `/ca-humble-object` | Separate hard-to-test UI and framework code from testable business logic |
| `/ca-ports-adapters` | Design pluggable interfaces using the Ports and Adapters (Hexagonal) pattern |
| `/ca-boundary-objects` | Design request models, response models, presenters, and controllers at architectural boundaries |
| `/ca-details` | Treat frameworks, databases, and the web as swappable details, not architecture |
| `/ca-testing-strategy` | Apply a layered testing strategy aligned with Clean Architecture boundaries |

---

## Engineering Practices
> Cross-stack practices: security, API design, migrations, testing, observability, CI/CD

| Skill | Description |
|---|---|
| `/eng-guide` | Choose the right engineering practice skill for your current problem |
| `/eng-security-review` | Review code for OWASP ASVS security risks — injection, auth, secrets, PII |
| `/eng-code-quality-review` | Review existing code for structure or readability, one lens per run |
| `/eng-refactoring` | Restructure existing code without changing its behaviour |
| `/eng-code-writing` | Add or change code by reusing what exists and staying within the request |
| `/eng-lgpd` | Ensure LGPD compliance — legal basis, retention, anonymization, data subject rights |
| `/eng-api-design` | Design REST APIs with correct versioning, contracts, pagination, and status codes |
| `/eng-db-migration` | Review database migrations for safety — breaking changes, locks, and zero-downtime risks |
| `/eng-testing-strategy` | Apply the test pyramid — when to use unit, integration, and e2e tests |
| `/eng-observability` | Implement structured logging, request correlation, and LGPD-safe log hygiene |
| `/eng-twelve-factor` | Review applications against the twelve-factor methodology for cloud-native readiness |
| `/eng-cicd-review` | Review CI/CD pipelines for quality gates, security scanning, and secrets hygiene |
| `/eng-error-handling` | Design retry, circuit breaker, timeout, DLQ, and fallback strategies |
| `/eng-performance-review` | Diagnose N+1 queries, missing indexes, ineffective caching, and slow endpoints |
| `/eng-contract-testing` | Verify service integration contracts with consumer-driven tests and schema validation |
| `/eng-runbook` | Write operational runbooks that an on-call engineer can follow under pressure |

---

## AI / LLM

| Skill | Description |
|---|---|
| `/ai-guide` | Choose the right AI skill — prompt design, evaluation, or LLM integration |
| `/ai-prompt-design` | Design effective prompts — system instructions, few-shot examples, output format, and guardrails |
| `/ai-evaluation` | Measure LLM output quality with evals, LLM-as-judge, and regression suites |
| `/ai-llm-integration` | Integrate LLM APIs safely — cost, latency, retries, streaming, and prompt injection defense |

---

## Architecture Decision Records
> ADR lifecycle management

| Skill | Description |
|---|---|
| `/adr-reader` | Consult Architecture Decision Records with token-efficient cascade loading |
| `/adr-writer` | Create consistent Architecture Decision Records and keep the index in sync |
| `/architecture-review` | Review architectural proposals for soundness and ADR alignment |

---

## Code Quality

| Skill | Description |
|---|---|
| `/code-review` | Review code changes for correctness, clarity, and consistency |

---

## Token Efficiency
> Worker model and channel are configured per provider via the `Delegation settings` fragment

| Skill | Description |
|---|---|
| `/model-delegate` | Delegate bulk file reads and boilerplate generation to a cheaper worker model |

---

## Project Management

| Skill | Description |
|---|---|
| `/user-story-writer` | Guide a brainstorming dialogue to write a User Story with Given/When/Then acceptance criteria |
| `/issue-writer` | Create context-rich GitHub/GitLab issues with enough information for AI agents to implement independently |
| `/issue-orchestrator` | Work through a list of issues one at a time, with one agent per issue and every doubt sent to the user |

---

## Quick reference: start here

- **New feature idea to formalize?** → `/user-story-writer`
- **New feature?** → `/ca-use-case` then `/ddd-aggregate`
- **Integration with external system?** → `/ca-ports-adapters` + `/ddd-anti-corruption-layer`
- **System landscape / context boundaries?** → `/ddd-context-map`
- **Code review?** → `/code-review` + `/ca-solid`
- **Architecture decision?** → `/adr-writer` + `/architecture-review`
- **Unsure which DDD pattern?** → `/ddd-guide`
- **Unsure which CA pattern?** → `/ca-guide`
- **Unsure which engineering practice?** → `/eng-guide`
- **Unsure which AI skill?** → `/ai-guide`
- **Security review?** → `/eng-security-review`
- **LGPD / personal data?** → `/eng-lgpd`
- **API design?** → `/eng-api-design`
- **Database migration?** → `/eng-db-migration`
- **Distributed system resilience?** → `/eng-error-handling`
- **Performance problem?** → `/eng-performance-review`
- **Service contracts?** → `/eng-contract-testing`
- **Writing an alert runbook?** → `/eng-runbook`
- **Creating a GitHub/GitLab issue for an AI agent?** → `/issue-writer`
- **Several issues to implement in sequence?** → `/issue-orchestrator`
- **Large files or many files to read, or boilerplate to generate?** → `/model-delegate`
- **LLM prompt?** → `/ai-prompt-design`
- **LLM quality / evals?** → `/ai-evaluation`
- **LLM API integration?** → `/ai-llm-integration`

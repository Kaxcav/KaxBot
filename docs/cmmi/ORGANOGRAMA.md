# 🏛️ Organograma Estrutural Vivo — KaxBot

> **Revisão:** `12` · **Estado Global CMMI:** `PlannedAndLocked` · **Fonte Canônica:** `docs/cmmi/organograma.json`

## 1. Plano 1 — Arquitetura do Software (WBS)

```mermaid
flowchart TD
    N_root_kaxbot["ProductRoot: KaxBot<br/>[PlannedAndLocked]"]
    N_sub_github["Subsystem: .github<br/>[domain]"]
    N_sub_docs["Subsystem: docs<br/>[domain]"]
    N_sub_kaxbot["Subsystem: kaxbot<br/>[domain]"]
    N_sub_requirements["Subsystem: requirements<br/>[ui]"]
    N_sub_root_files["Subsystem: root-files<br/>[domain]"]
    N_sub_schema["Subsystem: schema<br/>[domain]"]
    N_sub_tests["TestSuite: tests<br/>@REQ-TEST-001, @REQ-PG-001, @REQ-AUDIO-001, @REQ-VER-001, @REQ-SLASH-001, @REQ-ENVAPI-001, @REQ-MUNAY-001, @REQ-MUNAY-002, @REQ-MUNAY-003, @REQ-MUNAY-004, @REQ-MUNAY-005"]
    N_sub_tools["Subsystem: tools<br/>[domain]"]
    N_sub_docker["Subsystem: docker<br/>[infrastructure]"]

    N_root_kaxbot --> N_sub_github
    N_root_kaxbot --> N_sub_docs
    N_root_kaxbot --> N_sub_kaxbot
    N_root_kaxbot --> N_sub_requirements
    N_root_kaxbot --> N_sub_root_files
    N_root_kaxbot --> N_sub_schema
    N_root_kaxbot --> N_sub_tests
    N_root_kaxbot --> N_sub_tools
    N_root_kaxbot --> N_sub_docker
```

## 2. Matriz de Rastreabilidade Bidirecional (`REQM / CM`)

| Requisito (`@REQ-*`) | Nó do Organograma | Camada | `write_globs` Autorizados | Estado CMMI | Testes |
|---|---|---|---|---|---|
| `@REQ-KAXBOT-001` | `root-kaxbot` | `domain` | `**` | `PlannedAndLocked` | `green` |
| `@REQ-CI-001` | `sub-github` | `domain` | `.github/**` | `PlannedAndLocked` | `green` |
| `@REQ-DOCS-001` | `sub-docs` | `domain` | `docs/**` | `PlannedAndLocked` | `green` |
| `@REQ-AUDIO-001` | `sub-docs` | `domain` | `docs/**` | `PlannedAndLocked` | `green` |
| `@REQ-CORE-001` | `sub-kaxbot` | `domain` | `kaxbot/**` | `RequirementsSpecified` | `green` |
| `@REQ-PG-001` | `sub-kaxbot` | `domain` | `kaxbot/**` | `RequirementsSpecified` | `green` |
| `@REQ-AUDIO-001` | `sub-kaxbot` | `domain` | `kaxbot/**` | `RequirementsSpecified` | `green` |
| `@REQ-VER-001` | `sub-kaxbot` | `domain` | `kaxbot/**` | `RequirementsSpecified` | `green` |
| `@REQ-SLASH-001` | `sub-kaxbot` | `domain` | `kaxbot/**` | `RequirementsSpecified` | `green` |
| `@REQ-ENVAPI-001` | `sub-kaxbot` | `domain` | `kaxbot/**` | `RequirementsSpecified` | `green` |
| `@REQ-MUNAY-001` | `sub-kaxbot` | `domain` | `kaxbot/**` | `RequirementsSpecified` | `green` |
| `@REQ-MUNAY-002` | `sub-kaxbot` | `domain` | `kaxbot/**` | `RequirementsSpecified` | `green` |
| `@REQ-MUNAY-003` | `sub-kaxbot` | `domain` | `kaxbot/**` | `RequirementsSpecified` | `green` |
| `@REQ-MUNAY-004` | `sub-kaxbot` | `domain` | `kaxbot/**` | `RequirementsSpecified` | `green` |
| `@REQ-MUNAY-005` | `sub-kaxbot` | `domain` | `kaxbot/**` | `RequirementsSpecified` | `green` |
| `@REQ-DEPS-001` | `sub-requirements` | `ui` | `requirements/**` | `PlannedAndLocked` | `green` |
| `@REQ-PKG-001` | `sub-root-files` | `domain` | `*` | `PlannedAndLocked` | `green` |
| `@REQ-PG-001` | `sub-root-files` | `domain` | `*` | `PlannedAndLocked` | `green` |
| `@REQ-AUDIO-001` | `sub-root-files` | `domain` | `*` | `PlannedAndLocked` | `green` |
| `@REQ-SCHEMA-001` | `sub-schema` | `domain` | `schema/**` | `PlannedAndLocked` | `green` |
| `@REQ-TEST-001` | `sub-tests` | `test` | `tests/**` | `PlannedAndLocked` | `green` |
| `@REQ-PG-001` | `sub-tests` | `test` | `tests/**` | `PlannedAndLocked` | `green` |
| `@REQ-AUDIO-001` | `sub-tests` | `test` | `tests/**` | `PlannedAndLocked` | `green` |
| `@REQ-VER-001` | `sub-tests` | `test` | `tests/**` | `PlannedAndLocked` | `green` |
| `@REQ-SLASH-001` | `sub-tests` | `test` | `tests/**` | `PlannedAndLocked` | `green` |
| `@REQ-ENVAPI-001` | `sub-tests` | `test` | `tests/**` | `PlannedAndLocked` | `green` |
| `@REQ-MUNAY-001` | `sub-tests` | `test` | `tests/**` | `PlannedAndLocked` | `green` |
| `@REQ-MUNAY-002` | `sub-tests` | `test` | `tests/**` | `PlannedAndLocked` | `green` |
| `@REQ-MUNAY-003` | `sub-tests` | `test` | `tests/**` | `PlannedAndLocked` | `green` |
| `@REQ-MUNAY-004` | `sub-tests` | `test` | `tests/**` | `PlannedAndLocked` | `green` |
| `@REQ-MUNAY-005` | `sub-tests` | `test` | `tests/**` | `PlannedAndLocked` | `green` |
| `@REQ-TOOLS-001` | `sub-tools` | `domain` | `tools/**` | `PlannedAndLocked` | `green` |
| `@REQ-PG-001` | `sub-docker` | `infrastructure` | `docker/**` | `PlannedAndLocked` | `untested` |
| `@REQ-MUNAY-002` | `sub-docker` | `infrastructure` | `docker/**` | `PlannedAndLocked` | `untested` |

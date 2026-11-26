# GRAPH — Documentação Viva do Sistema

> Gerado automaticamente pela skill `living-graph` a partir de [ANALISE-CODIGO.md](file:///home/david/Projetos/AssistentJarvis/docs/ANALISE-CODIGO.md).
> **Não edite manualmente.** Atualize após mudanças de código conforme `fluxo-documentacao-obrigatorio`.
> Última atualização: 2026-11-26 11:53
> Versão: 1.1.0

---

## Visão Geral

**Sistema:** AssistentJarvis (J.A.R.V.I.S. / `cachy-assistant`)
**Linguagem:** Python >= 3.12 (`uv` + `.venv`)
**Interfaces / Frameworks:** MCP (`mcp.server.fastmcp` / `ClientSession`), Ollama REST (`/api/chat`), PyQt6 GUI, Rich CLI, Unix Domain Sockets
**Banco de dados:** SQLite (`memory.db`: tabelas `messages` e `task_runs`) + JSON/Markdown (`data/failure_ledger.json`, `docs/FAILURE-LEDGER.md`)
**Arquitetura:** Daemon Unix-Socket + Orquestrador Multi-Estágio (`Contexto → Planejador/Mapa Mental → Executor Supervisionado → 5 Quality Gates → Revisor Independente → Fail-Closed`) + Servidores MCP via stdio

### Métricas
- Módulos documentados: 15 arquivos em `src/` e `src/mcp_servers/`
- Ferramentas MCP locais: 21 (`dev_server`: 7, `os_server`: 3, `google_server`: 8, `web_server`: 2 + externo opcional `DarkChannelStudio`)
- Fluxos end-to-end: 3 principais (`coding_*`, `tool_action`, `qa_only`)

---

## Mapa de Módulos

### `src/daemon.py`
**Responsabilidade:** Servidor assíncrono em Unix Domain Socket (`assistant.sock`) que recebe prompts JSON e delega ao `AssistantOrchestrator`.

| Método | Entrada | Saída | Efeitos |
|---|---|---|---|
| `main()` | - | `None` | Cria socket `0o600`, inicia sessões MCP e serve clientes |
| `handle_client(reader, writer)` | `StreamReader`, `StreamWriter` | `None` | Lê JSON `{prompt, images}`, chama `orchestrator.handle_prompt`, trata `BrokenPipeError` |

- Usa: `src/orchestrator.py`
- Usado por: `cachy-assistant.service`, `src/cli.py`, `src/gui.py`

---

### `src/orchestrator.py`
**Responsabilidade:** Orquestra todo o ciclo de entendimento de contexto, planejamento com mapa mental, execução, quality gates, revisão independente, fail-closed e evolução de falhas.

| Método | Entrada | Saída | Efeitos |
|---|---|---|---|
| `AssistantOrchestrator.start()` | - | `None` | Conecta servidores MCP via stdio e registra ferramentas |
| `AssistantOrchestrator.handle_prompt(user_prompt, images)` | `str`, `list[str] \| None` | `dict` (`model`, `reply`) | Processa `/clear`, `/falhas`, `/evoluir`, pausa GPU, roteia entre pipelines |
| `_gather_context(user_prompt, images)` | `str`, `list[str]` | `dict` | Lê memória SQLite, árvore de projetos, visão e regras do `FailureLedger` |
| `_create_plan_and_mental_map(user_prompt, ctx)` | `str`, `dict` | `ExecutionPlan` | Chama `model_planner` (`format="json"`) e aplica guardrails de `task_type` |
| `_run_coder_loop(...)` | `ExecutionPlan`, `str`, `dict`, ... | `tuple[str, list, set[str]]` | Executa `model_code` (ou `model_override`) com compactação de contexto e checagem mid-flight |
| `_run_repair_pass(...)` | plano, erro, ciclo, modelos | `tuple[str, ValidationReport, AlignmentReport]` | Executa correção (escalando para `model_code_fallback` após ciclo 0) e revalida todos os gates |
| `_independent_review(...)` | pedido, plano, diff, gates | `dict` (`verdict`, `alignment_score`, ...) | Chama `model_reviewer` em contexto limpo |
| `_execute_coding_pipeline(...)` | pedido, ctx, plan | `dict` | Executa `create_project`, `validate_project_full`, ciclos de reparo, review e bloqueio fail-closed |
| `_execute_tool_action_pipeline(...)` | pedido, ctx, plan, images | `dict` | Executa ferramentas MCP operacionais e verifica erros/alucinações |
| `MemoryStore.record_run(...)` | metadados da execução | `None` | Grava telemetria na tabela `task_runs` em `memory.db` |

- Usa: `src/failure_ledger.py`, `src/mental_map.py`, `src/project_validator.py`, `src/security.py`, Ollama `/api/chat`, servidores MCP
- Usado por: `src/daemon.py`

---

### `src/mental_map.py`
**Responsabilidade:** Define o modelo de Plano e Mapa Mental, renderiza diagramas Mermaid em `<projeto>/.jarvis/MENTAL-MAP.md` e avalia aderência durante a execução.

| Função | Entrada | Saída | Efeitos |
|---|---|---|---|
| `parse_plan_from_llm(...)` | JSON bruto do LLM | `ExecutionPlan` | Extrai `nodes`, `edges`, `steps`, `invariants`, `acceptance_criteria` |
| `render_mental_map_markdown(plan, alignment)` | `ExecutionPlan`, `AlignmentReport \| None` | `str` | Gera Markdown + diagrama `flowchart LR` Mermaid |
| `save_project_mental_map(plan, project_dir, alignment)` | `ExecutionPlan`, `Path`, ... | `Path` | Persiste `.jarvis/mental_map.json` e `.jarvis/MENTAL-MAP.md` |
| `evaluate_midflight_alignment(plan, project_dir, touched_files)` | `ExecutionPlan`, `Path`, `set[str]` | `AlignmentReport` | Verifica arquivos/nós faltantes e templates não substituídos |

- Usado por: `src/orchestrator.py`

---

### `src/failure_ledger.py`
**Responsabilidade:** Documento mental persistente de falhas, análise de causa raiz, contagem de recorrências e auto-evolução de regras preventivas.

| Método | Entrada | Saída | Efeitos |
|---|---|---|---|
| `FailureLedger.record_failure(...)` | `stage`, `stack`, `project`, `evidence` | `FailureEntry` | Deduplica por fingerprint, grava JSON e regenera `docs/FAILURE-LEDGER.md` |
| `FailureLedger.record_recovery(failure_ids, resolution_note)` | `list[str]`, `str` | `None` | Incrementa `validated_recoveries` e marca status `validated` |
| `FailureLedger.get_relevant_lessons(stack, prompt, limit)` | `str`, `str`, `int` | `list[FailureEntry]` | Ranqueia lições por stack e recorrência |
| `FailureLedger.evolve_with_reflection(llm_reflect_fn)` | callback async opcional | `str` | Consolida/refina regras e promove padrões >=3x para `[PRIORIDADE MÁXIMA]` |

- Persiste em: `data/failure_ledger.json`, `docs/FAILURE-LEDGER.md`
- Usado por: `src/orchestrator.py`

---

### `src/project_validator.py`
**Responsabilidade:** Executa o pipeline determinístico de 5 Quality Gates na sandbox `bwrap` e fornece helpers Git/diff.

| Função | Entrada | Saída | Efeitos |
|---|---|---|---|
| `run_bwrap(proj_dir, command, timeout, allow_net, nuget_rw)` | `Path`, `str`, ... | `CompletedProcess` | Isola comando em Bubblewrap com `/etc/ca-certificates`, `/run/user/<uid>` e cache NuGet/NPM |
| `gate_integrity(proj, fe_dir)` | `Path`, `Path \| None` | `GateResult` | Bloqueia stubs/TODOs/`NotImplemented`, valida `.slnx`, DI em `Program.cs` e rotas API↔React |
| `gate_build(proj, fe_dir)` | `Path`, `Path \| None` | `GateResult` | Executa `dotnet restore/build --disable-build-servers`, `cargo check`, `py_compile` + import check e `npm run build` |
| `gate_tests(proj, fe_dir, require_tests)` | `Path`, `Path \| None`, `bool` | `GateResult` | Executa `dotnet test`, `unittest`/`pytest`, `cargo test`, `npm test` |
| `gate_smoke(proj, fe_dir)` | `Path`, `Path \| None` | `GateResult` | Sobe `.NET WebApplication` na sandbox validando porta HTTP e verifica integridade do bundle `dist/` |
| `gate_security_ux(proj, fe_dir)` | `Path`, `Path \| None` | `GateResult` | Audita AppSec (XSS, `eval`, `AllowAnyOrigin`, segredos, SQL concatenado) e ARIA |
| `validate_project_full(proj_dir, require_tests, require_smoke)` | `Path`, `bool`, `bool` | `ValidationReport` | Executa os 5 gates em sequência |

- Usado por: `src/orchestrator.py`, `src/mcp_servers/dev_server.py`

---

### `src/security.py` e Servidores MCP (`src/mcp_servers/*`)
- `src/security.py`: `authorize_tool_call` classifica ferramentas em níveis `1..3`, exige HITL via `kdialog`/`zenity` no nível 3 ou nível 2 contaminado por `<untrusted_email_content>`, e grava `audit.log`.
- `src/mcp_servers/dev_server.py`: `list_projects`, `list_project_files`, `get_project_diff`, `create_project`, `read_project_file`, `write_project_file`, `check_project` (delega para `validate_project_full`).
- `src/mcp_servers/os_server.py`: `system_health`, `run_in_sandbox`, `run_host_command`.
- `src/mcp_servers/google_server.py`: Calendar + Gmail (`list_upcoming_events`, `create_calendar_event`, `update_calendar_event`, `delete_calendar_event`, `list_unread_emails`, `search_emails`, `read_email`, `create_email_draft`).
- `src/mcp_servers/web_server.py`: `web_search`, `search_place`.

---

## Fluxos End-to-End

### Fluxo 1: Desenvolvimento/Correção de Sistema (`coding_new` / `coding_edit`)
**Gatilho:** Prompt de criação/correção em `assistant.sock` (GUI, CLI ou voz)

```
1. Stage 0 (_gather_context): carrega memória, árvore ~/Projetos, visão (se imagem) e regras do FailureLedger
2. Stage 1 (_create_plan_and_mental_map): Planejador gera ExecutionPlan + nós/contratos do Mapa Mental
3. Persistência: create_project (se novo), captura baseline_sha Git e salva <proj>/.jarvis/MENTAL-MAP.md
4. Stage 2 (_run_coder_loop): model_code implementa via write_project_file com checagem contínua de alinhamento
5. Stage 3 (validate_project_full): roda Gate 1 (Anti-Stub/DI) → Gate 2 (Build/Imports) → Gate 3 (Testes) → Gate 4 (Smoke) → Gate 5 (AppSec/UX)
   ├── Se falhar: grava em FailureLedger → loop de reparo dirigido (até max_repair_cycles) → revalida
   └── Se passar: grava recuperação no FailureLedger e segue ao Stage 4
6. Stage 4 (_independent_review): model_reviewer (contexto limpo) avalia Pedido + Mapa Mental + git diff + Gates
   ├── Se REJECTED: grava em FailureLedger → devolve ao Coder → revalida Gates + Reviewer
   └── Se APPROVED: entrega resposta com evidências reais
7. Fail-Closed: se esgotar ciclos com qualquer Gate FAIL ou REJECTED → bloqueia entrega otimista e reporta erros exatos + baseline_sha
```

### Fluxo 2: Tarefas Operacionais (`tool_action`) e Consultas (`qa_only`)
- `tool_action`: Planeja passos → executa ferramentas MCP sob `authorize_tool_call` (e guarda anti-alucinação para `studio_*`) → `_independent_review` valida coerência entre saídas reais das ferramentas e resposta.
- `qa_only`: Planeja mapa mental da resposta → responde com `model_general` sem inventar execuções locais.

---

## Grafo de Dependências

```
src/cli.py ────┐
src/gui.py ────┼──(Unix Socket)──→ src/daemon.py ──→ src/orchestrator.py
src/voice.py ──┘                                       ├──→ src/mental_map.py
                                                       ├──→ src/failure_ledger.py ──→ docs/FAILURE-LEDGER.md
                                                       ├──→ src/project_validator.py
                                                       ├──→ src/security.py ──→ audit.log
                                                       └──(MCP stdio)──→ src/mcp_servers/dev_server.py ──→ src/project_validator.py
                                                                         src/mcp_servers/os_server.py
                                                                         src/mcp_servers/google_server.py
                                                                         src/mcp_servers/web_server.py
```

**Módulos críticos (maior impacto):**
1. `src/project_validator.py` — usado tanto por `src/orchestrator.py` quanto por `src/mcp_servers/dev_server.py`
2. `src/orchestrator.py` — coordena todo o pipeline e persistência em `memory.db` / `FailureLedger`

---

## Changelog do Grafo

| Data | Versão | O que mudou |
|---|---|---|
| 2026-11-26 | 1.0.0 | Geração inicial documentando o orquestrador interno multi-estágio, mapa mental, failure ledger e pipeline de 5 Quality Gates |
| 2026-11-26 | 1.1.0 | Adicionado `model_code_fallback` (`devstral-small-2:latest`) e `_run_repair_pass` com escalação cross-model sobre `qwen3-coder:30b` |

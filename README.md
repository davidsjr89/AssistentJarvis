# AssistentJarvis (J.A.R.V.I.S. / CachyOS Assistant)

Assistente local em Linux CachyOS com modelos via Ollama, ferramentas MCP (desenvolvimento em sandbox `bwrap`, sistema operacional, Google Calendar/Gmail, busca web e `DarkChannelStudio`), interface desktop PyQt6, CLI, voz (`whisper.cpp` + `piper`) e orquestrador interno multi-estágio **fail-closed**.

Consulte o grafo técnico completo do sistema em [docs/GRAPH.md](docs/GRAPH.md), o inventário detalhado em [docs/ANALISE-CODIGO.md](docs/ANALISE-CODIGO.md) e o documento mental de falhas em [docs/FAILURE-LEDGER.md](docs/FAILURE-LEDGER.md).

---

## Arquitetura do Orquestrador Interno

Toda solicitação enviada ao daemon (`src/daemon.py` → `src/orchestrator.py`) passa pelas etapas abaixo:

1. **Entendimento de Contexto (`_gather_context`):** lê histórico recente do SQLite (`memory.db`), projetos existentes em `~/Projetos`, mapa mental anterior do projeto (`.jarvis/MENTAL-MAP.md`), análise visual com `model_general` (quando há imagens) e regras ativas do `FailureLedger`.
2. **Planejamento & Mapa Mental (`_create_plan_and_mental_map`):** `model_planner` gera um plano estruturado (`ExecutionPlan` em `src/mental_map.py`) com nós, contratos (arestas), invariantes, passos e critérios de aceite. Em tarefas de código, persiste `.jarvis/mental_map.json` e `.jarvis/MENTAL-MAP.md` (com diagrama Mermaid).
3. **Execução Supervisionada + Alinhamento Contínuo (`_run_coder_loop` / `_execute_tool_action_pipeline`):**
   - `model_code` implementa em `~/Projetos/<projeto>` via MCP (`create_project`, `write_project_file`, `read_project_file`), enquanto `evaluate_midflight_alignment` verifica no disco se todos os nós e arquivos planejados estão sendo cobertos sem templates pendentes.
   - Ferramentas operacionais passam por `authorize_tool_call` (`src/security.py`), com aprovação HITL (`kdialog`/`zenity`) para nível 3 ou contexto externo (`<untrusted_email_content>`).
4. **Pipeline Determinístico de 5 Quality Gates (`src/project_validator.py`):**
   - **Gate 1 — Integridade & Anti-Stub (`gate_integrity`):** bloqueia `NotImplementedException`/`NotImplementedError`/`todo!()`, comentários de simulação/placeholder/`TODO`, `.slnx` inválido, ausência de `<AllowMissingPrunePackageData>`, falta de registro DI em `Program.cs` e divergência de rotas entre backend e frontend React.
   - **Gate 2 — Build & Análise Estática (`gate_build`):** executa `dotnet restore`/`dotnet build` na sandbox `bwrap`, `cargo check`, `py_compile` + checagem real de imports em Python e `npm run build` (`dist/`).
   - **Gate 3 — Testes Automatizados (`gate_tests`):** executa `dotnet test`, `unittest`/`pytest`, `cargo test` ou `npm test` (exige testes reais em código com lógica de negócio quando `require_tests_for_code = true`).
   - **Gate 4 — Smoke Test Runtime (`gate_smoke`):** inicializa APIs `.NET WebApplication` em porta local isolada na sandbox para detectar falhas de DI/startup em runtime e valida integridade do bundle `dist/` no React+Vite.
   - **Gate 5 — Segurança & UX (`gate_security_ux`):** detecta `dangerouslySetInnerHTML`, `eval()`, `new Function()`, `AllowAnyOrigin()`, segredos hardcoded, SQL interpolado e ausência de atributos ARIA no React.
5. **Revisor Independente (`_independent_review`):** `model_reviewer`, em contexto limpo, compara o pedido original, o Mapa Mental, o `git diff` real e o resultado dos Quality Gates (`APPROVED` ou `REJECTED`).
6. **Entrega Fail-Closed & Auto-Evolução (`src/failure_ledger.py`):**
   - Só declara sucesso quando os 5 gates passam **e** o revisor aprova.
   - Toda falha encontrada nos gates ou na revisão é gravada em `data/failure_ledger.json` e `docs/FAILURE-LEDGER.md`, entra no ciclo de auto-correção (`max_repair_cycles`, com escalação automática para `model_code_fallback` após o ciclo 0), marca recuperação validada quando corrigida (`record_recovery`) e bloqueia respostas otimistas se o erro persistir.

---

## Estrutura de Arquivos

- `config.toml` — configuração de modelos Ollama, parâmetros do orquestrador, caminhos e voz.
- `src/daemon.py` — servidor Unix Socket (`assistant.sock`).
- `src/orchestrator.py` — `AssistantOrchestrator` e `MemoryStore`.
- `src/mental_map.py` — `ExecutionPlan`, geração de `.jarvis/MENTAL-MAP.md` e `evaluate_midflight_alignment`.
- `src/failure_ledger.py` — `FailureLedger` (`data/failure_ledger.json` e `docs/FAILURE-LEDGER.md`).
- `src/project_validator.py` — sandbox `bwrap` e os 5 Quality Gates.
- `src/security.py` — política de autorização HITL e auditoria (`audit.log`).
- `src/mcp_servers/dev_server.py` — ferramentas MCP de projeto em `~/Projetos` (`check_project`, `get_project_diff`, etc.).
- `src/mcp_servers/os_server.py`, `google_server.py`, `web_server.py` — servidores MCP de sistema, Google Workspace e busca web.
- `src/cli.py`, `src/gui.py`, `src/voice.py` — clientes CLI, GUI PyQt6 e voz.
- `tests/test_orchestrator_system.py` — suíte de testes unitários e de integração.

---

## Configuração (`config.toml`)

```toml
[ollama]
base_url = "http://127.0.0.1:11434/v1"
model_general = "gemma4:12b"
model_code = "qwen3-coder:30b"
model_code_fallback = "devstral-small-2:latest"
model_planner = "qwen3-coder:30b"
model_reviewer = "devstral-small-2:latest"
keep_alive = "15m"

[orchestrator]
max_coder_steps = 24
max_repair_cycles = 4
num_ctx = 32768
require_tests_for_code = true
require_smoke_test = true
```

---

## Como Executar e Testar

```bash
# Rodar a suíte de testes do orquestrador e dos Quality Gates
.venv/bin/python -m unittest discover -s tests -v

# Iniciar o daemon manualmente (ou via systemd user unit cachy-assistant.service)
.venv/bin/python src/daemon.py

# Usar via CLI ou GUI
.venv/bin/python src/cli.py
.venv/bin/python src/gui.py
```

### Comandos Especiais no Chat (CLI / GUI)

- `/falhas` (ou `/failures`) — exibe o resumo atual do Documento Mental de Falhas e regras preventivas ativas.
- `/evoluir` (ou `/evolve`) — executa um ciclo de reflexão sobre falhas abertas/recorrentes e refina as regras em `docs/FAILURE-LEDGER.md`.
- `/clear` — limpa o histórico de mensagens em `memory.db` (mantendo `failure_ledger.json` e `task_runs`).

### Tratamento de Falhas na Entrega

Se um projeto continuar falhando após `max_repair_cycles`, o orquestrador bloqueia a entrega otimista retornando `ENTREGA BLOQUEADA (Fail-Closed)` com o status de cada gate, os erros exatos, os IDs registrados em `docs/FAILURE-LEDGER.md` e o hash Git anterior (`baseline_sha`) para rollback.

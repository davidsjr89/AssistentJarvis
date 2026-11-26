# Análise Técnica do Código — AssistentJarvis (J.A.R.V.I.S.)

> Atualizado em `2026-11-26 00:40` • Baseado na leitura direta dos arquivos-fonte em `src/`, `src/mcp_servers/`, `tests/` e `config.toml`.

## 1. Inventário do Repositório

- **Linguagem / Runtime:** Python `>=3.12` (`.venv/` gerenciado por `uv`), ferramentas locais C/C++ (`whisper.cpp`, `piper`) em `tools/` (ignoradas do git).
- **Dependências declaradas em `pyproject.toml`:** `mcp>=1.3.0,<2`, `openai>=1.60.0`, `rich>=13.9.0`, `keyring>=25.6.0`, `google-api-python-client>=2.160.0`, `google-auth-httplib2>=0.2.0`, `google-auth-oauthlib>=1.2.1`, `pyqt6>=6.7.0`, `markdown>=3.7`, `ddgs>=9.16.1`, `httpx>=0.28.1`.
- **Configuração (`config.toml`):**
  - `[ollama]`: `base_url`, `model_general` (`gemma4:12b`), `model_code` (`qwen3-coder:30b`), `model_code_fallback` (`devstral-small-2:latest`), `model_planner` (`qwen3-coder:30b`), `model_reviewer` (`devstral-small-2:latest`), `keep_alive` (`15m`).
  - `[orchestrator]`: `max_coder_steps` (`24`), `max_repair_cycles` (`4`), `num_ctx` (`32768`), `require_tests_for_code` (`true`), `require_smoke_test` (`true`).
  - `[paths]`: `workspace`, `socket_path`, `db_path`, `audit_log`, `failure_ledger_json`, `failure_ledger_md`.
  - `[voice]`: caminhos para `whisper-cli`, modelo Whisper, `piper` e voz ONNX pt-BR.

## 2. Módulos, Símbolos e Responsabilidades

| Arquivo | Símbolos Principais | Responsabilidade |
|---|---|---|
| `src/daemon.py` | `main()`, `handle_client(reader, writer)` | Servidor Unix Socket (`assistant.sock`, permissão `0o600`) que instancia `AssistantOrchestrator(CONFIG)` e trata `BrokenPipeError`/`ConnectionResetError`. |
| `src/orchestrator.py` | `MemoryStore`, `AssistantOrchestrator` (`start`, `handle_prompt`, `_gather_context`, `_create_plan_and_mental_map`, `_run_coder_loop`, `_run_repair_pass`, `_independent_review`, `_execute_coding_pipeline`, `_execute_tool_action_pipeline`, `_execute_qa_pipeline`, `close`) | Orquestrador interno multi-estágio: Contexto → Planejador/Mapa Mental → Execução Supervisionada + Alinhamento contínuo → Quality Gates + Reparo (com escalação cross-model para `model_code_fallback`) → Revisor Independente → Entrega Fail-Closed. |
| `src/mental_map.py` | `MentalMapNode`, `MentalMapEdge`, `PlanStep`, `ExecutionPlan`, `AlignmentReport`, `parse_plan_from_llm`, `render_mental_map_markdown`, `save_project_mental_map`, `evaluate_midflight_alignment` | Schema do Plano + Mapa Mental (diagrama Mermaid + nós/arestas/invariantes), persistência em `<projeto>/.jarvis/` e verificação contínua de aderência no disco. |
| `src/failure_ledger.py` | `FailureEntry`, `FailureLedger` (`record_failure`, `record_recovery`, `get_relevant_lessons`, `format_lessons_for_prompt`, `evolve_with_reflection`, `format_summary_for_user`, `render_markdown`) | Documento mental persistente de falhas (`data/failure_ledger.json` e `docs/FAILURE-LEDGER.md`), com deduplicação por fingerprint, classificação de causa raiz, contagem de recorrências e evolução automática de regras. |
| `src/project_validator.py` | `GateResult`, `ValidationReport`, `run_bwrap`, `get_head_sha`, `get_diff_summary`, `detect_stack`, `gate_integrity`, `gate_build`, `gate_tests`, `gate_smoke`, `gate_security_ux`, `validate_project_full` | Pipeline determinístico de 5 Quality Gates na sandbox Bubblewrap (`bwrap`) para `.NET`, `Python`, `Rust` e `React+Vite`. |
| `src/security.py` | `TOOL_LEVELS`, `SAFE_READONLY_BINS`, `SAFE_DEV_PATTERNS`, `authorize_tool_call`, `log_audit` | Controle de acesso HITL por nível de risco (1=leitura, 2=escrita em workspace/agenda/rascunho, 3=host/deleção), taint tracking de e-mails e registro em `audit.log`. |
| `src/cli.py` | `send_prompt(prompt)`, `interactive_loop()`, `main()` | Cliente CLI via `assistant.sock` (timeout `1800s`) com suporte a `/clear`, `/falhas` e `/evoluir`. |
| `src/gui.py` | `PromptWorker`, `TelemetryWorker`, `VoiceWorker`, `ArcReactorWidget`, `JarvisWindow` | Interface desktop PyQt6 com telemetria GPU/RAM, pausa visual para renderização do `DarkChannelStudio`, entrada de voz/imagem e socket timeout `1800s`. |
| `src/voice.py` | `speak(text)`, `main()` | Captura de áudio via `pw-record` + transcrição com `whisper-cli` + síntese com `piper`/`pw-play`. |
| `src/auth_google.py` | `main()` | Fluxo OAuth 2.0 local salvando credenciais Google no `keyring`. |
| `src/proactive_check.py` | `main()` | Consulta eventos próximos do Google Calendar e dispara `notify-send`. |
| `src/mcp_servers/dev_server.py` | `list_projects`, `list_project_files`, `get_project_diff`, `create_project`, `read_project_file`, `write_project_file`, `check_project` | Servidor MCP de desenvolvimento em `~/Projetos` com versionamento Git automático e delegação do `check_project` para `validate_project_full`. |
| `src/mcp_servers/os_server.py` | `system_health`, `run_in_sandbox`, `run_host_command` | Servidor MCP de saúde de hardware/sistema, execução isolada em `bwrap` e comandos no host (Nível 3). |
| `src/mcp_servers/google_server.py` | `list_upcoming_events`, `create_calendar_event`, `update_calendar_event`, `delete_calendar_event`, `list_unread_emails`, `search_emails`, `read_email`, `create_email_draft` | Servidor MCP de Google Calendar e Gmail com marcação `<untrusted_email_content>` em `read_email`. |
| `src/mcp_servers/web_server.py` | `web_search`, `search_place` | Servidor MCP de busca web (`ddgs`) e busca de endereços/estabelecimentos (DDGS + Nominatim). |

## 3. Pontos de Atenção e Riscos Mitigados

- **Sandbox `bwrap` para .NET 10 no Arch/CachyOS:**
  - `run_bwrap` agora monta `/etc/ca-certificates`, `/etc/hosts`, `/etc/nsswitch.conf`, `--tmpfs /run --dir /run/user/<uid>` com `XDG_RUNTIME_DIR=/run/user/<uid>`, evitando travamentos de resolução DNS/NuGet e falha de mutex `NuGet-Migrations`.
  - Comandos `dotnet` usam `--disable-build-servers -m:1 /p:UseSharedCompilation=false` e `DOTNET_CLI_DO_NOT_USE_MSBUILD_SERVER=1` para não deixar processos `MSBuild.dll` órfãos.
- **Fail-Closed e Anti-Alucinação:**
  - Nenhum código é declarado funcional sem aprovação simultânea dos 5 Quality Gates em `validate_project_full` e do `_independent_review`.
  - Se `max_repair_cycles` esgotar com falhas, o orquestrador bloqueia a entrega, registra no `FailureLedger` e informa o SHA Git de baseline para rollback.

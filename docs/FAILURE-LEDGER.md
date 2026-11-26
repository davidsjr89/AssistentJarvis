# Documento Mental de Falhas & Evolução Contínua — J.A.R.V.I.S.

> Atualizado automaticamente em `2026-11-26 11:56:59` • Fonte estruturada: `data/failure_ledger.json`

## Resumo Executivo

| Métrica | Valor |
|---|---|
| Padrões registrados | 8 |
| Recorrentes (atenção máxima) | 3 |
| Ativos em monitoramento | 5 |
| Validados após correção | 0 |

## Regras Preventivas Ativas (Injetadas no Planejamento e Revisão)

- **[FAIL-008] (dotnet / build_error — `recurring`, 10x):** [PRIORIDADE MÁXIMA] Manter o XML oficial <Solution> no .slnx e preservar Sdk/AllowMissingPrunePackageData nos .csproj. Evitar alterações manuais sem validação prévia.
- **[FAIL-003] (dotnet / stub_shortcut — `recurring`, 2x):** Implementar lógica real completa em todos os métodos e classes. Proibir o uso de NotImplementedException ou métodos vazios.
- **[FAIL-005] (general / hallucination — `recurring`, 2x):** Implementar um mecanismo de validação de Quality Gates antes de declarar a conclusão. Exigir aprovação de um Revisor Independente.
- **[FAIL-001] (dotnet / offline_nuget — `active`, 1x):** Verificar se o pacote NuGet é realmente necessário antes de adicioná-lo ao .csproj. Se for necessário, executar 'dotnet restore' antes de prosseguir com o build.
- **[FAIL-002] (dotnet / build_error — `active`, 1x):** Manter a estrutura original do .slnx (<Solution><Project Path="..." /></Solution>) e garantir que o .csproj utilize Microsoft.NET.Sdk.Web e <AllowMissingPrunePackageData>true</AllowMissingPrunePackageData>.
- **[FAIL-004] (dotnet / missing_di — `active`, 1x):** Registrar todos os serviços, repositórios e UseCases injetados em Program.cs usando AddScoped, AddSingleton ou AddTransient. Validar o registro no smoke test.
- **[FAIL-006] (python / runtime_crash — `active`, 1x):** Executar testes automatizados (unittest/pytest) para validar imports e lógica em Python. Usar uma sandbox para execução segura.
- **[FAIL-007] (react / contract_mismatch — `active`, 1x):** Alinhar URLs e métodos HTTP entre frontend/src/services/api.js e os Controllers/rotas do backend conforme o Mapa Mental. Validar o alinhamento antes da integração.

## Análise Detalhada por Falha (Causa Raiz & Histórico de Evolução)

### FAIL-008 — Estrutura .slnx/.csproj inválida no .NET
- **Status:** `recurring` | **Stack:** `dotnet` | **Categoria:** `build_error` | **Ocorrências:** 10 | **Recuperações validadas:** 0
- **Projetos afetados:** ai_orchestrator
- **Sintoma:** dotnet restore 'AiOrchestrator.slnx' falhou (exit 1):
- **Causa Raiz:** Arquivo de solution ou csproj alterado fora do formato esperado pelo SDK .NET 10
- **Regra Aprendida:** [PRIORIDADE MÁXIMA] Manter o XML oficial <Solution> no .slnx e preservar Sdk/AllowMissingPrunePackageData nos .csproj. Evitar alterações manuais sem validação prévia.
- **Última evidência:**
```text
dotnet restore 'AiOrchestrator.slnx' falhou (exit 1):
Determinando os projetos a serem restaurados...
/usr/share/dotnet/sdk/10.0.114/NuGet.targets(1294,5): error MSB4006: Há uma dependência circular no elemento gráfico de dependência circular de destino envolvendo o destino "_GenerateRestoreProjectPathWalk". [/workspace/src/AiOrchestrator.Application/AiOrchestrator.Application.csproj]

Foi encontrado um problema ao verificar as cargas de trabalho. Para obter mais informações, execute "dotnet workload update".
```
- **Linha do tempo de evolução:**
  - [2026-11-26T11:29:35] Recorrência #7 em 'ai_orchestrator' (etapa: Gate 2 (Build & Análise Estática)).
  - [2026-11-26T11:29:47] Recorrência #8 em 'ai_orchestrator' (etapa: Gate 2 (Build & Análise Estática)).
  - [2026-11-26T11:30:00] Recorrência #9 em 'ai_orchestrator' (etapa: Gate 2 (Build & Análise Estática)).
  - [2026-11-26T11:30:12] Recorrência #10 em 'ai_orchestrator' (etapa: Gate 2 (Build & Análise Estática)).
  - [2026-11-26T11:55:43] Evolução automática: Executar 'dotnet restore' após qualquer alteração em arquivos de solução ou projeto para garantir a integridade.
  - [2026-11-26T11:55:43] Promovida para PRIORIDADE MÁXIMA após 10 ocorrências.

### FAIL-003 — Uso de simulação/stub ou remoção de métodos para forçar compilação
- **Status:** `recurring` | **Stack:** `dotnet` | **Categoria:** `stub_shortcut` | **Ocorrências:** 2 | **Recuperações validadas:** 0
- **Projetos afetados:** ai_orchestrator
- **Sintoma:** Código entregue com '// Simulação', stubs vazios, NotImplementedException ou métodos removidos da interface apenas para passar no build.
- **Causa Raiz:** Entrega de código simulado ou placeholders para passar no build
- **Regra Aprendida:** Implementar lógica real completa em todos os métodos e classes. Proibir o uso de NotImplementedException ou métodos vazios.
- **Linha do tempo de evolução:**
  - [2026-11-26T00:41:01] Seed inicial registrado a partir do diagnóstico do sistema.
  - [2026-11-26T11:55:43] Evolução automática: Garantir que todos os requisitos da interface sejam implementados antes da entrega.

### FAIL-005 — Assistente afirma sucesso após limite de iterações ou falha de check
- **Status:** `recurring` | **Stack:** `general` | **Categoria:** `hallucination` | **Ocorrências:** 2 | **Recuperações validadas:** 0
- **Projetos afetados:** global
- **Sintoma:** O modelo responde 'pronto/funcionando' mesmo após erros de build ou limite do loop sem revalidar.
- **Causa Raiz:** Falta de bloqueio determinístico na saída do orquestrador
- **Regra Aprendida:** Implementar um mecanismo de validação de Quality Gates antes de declarar a conclusão. Exigir aprovação de um Revisor Independente.
- **Linha do tempo de evolução:**
  - [2026-11-26T00:41:01] Seed inicial registrado a partir do diagnóstico do sistema.
  - [2026-11-26T11:55:43] Evolução automática: Garantir que todas as etapas de validação sejam concluídas antes de considerar o trabalho finalizado.

### FAIL-001 — PackageReference NuGet sem restore ou desnecessário em .NET Web
- **Status:** `active` | **Stack:** `dotnet` | **Categoria:** `offline_nuget` | **Ocorrências:** 1 | **Recuperações validadas:** 0
- **Projetos afetados:** ai_orchestrator
- **Sintoma:** Falha de restore/build no .NET ao adicionar pacotes externos como Microsoft.Extensions.Http ou Swashbuckle sem necessidade.
- **Causa Raiz:** Adição desnecessária de PackageReference em .csproj sem garantir restore prévio em ambiente offline
- **Regra Aprendida:** Verificar se o pacote NuGet é realmente necessário antes de adicioná-lo ao .csproj. Se for necessário, executar 'dotnet restore' antes de prosseguir com o build.
- **Linha do tempo de evolução:**
  - [2026-11-26T00:41:01] Seed inicial registrado a partir do diagnóstico do sistema.
  - [2026-11-26T11:55:43] Evolução automática: Priorizar o uso de APIs nativas do .NET 10 SDK (Microsoft.NET.Sdk.Web) sempre que possível.

### FAIL-002 — Destruição do formato .slnx ou remoção do Sdk.Web/.csproj
- **Status:** `active` | **Stack:** `dotnet` | **Categoria:** `build_error` | **Ocorrências:** 1 | **Recuperações validadas:** 0
- **Projetos afetados:** ai_orchestrator
- **Sintoma:** Reescrita do arquivo .slnx para <ProjectGroup>/<Project Include> ou troca de Microsoft.NET.Sdk.Web para Microsoft.NET.Sdk na API.
- **Causa Raiz:** Reescrita incorreta de arquivos .slnx e .csproj, violando convenções do .NET 10
- **Regra Aprendida:** Manter a estrutura original do .slnx (<Solution><Project Path="..." /></Solution>) e garantir que o .csproj utilize Microsoft.NET.Sdk.Web e <AllowMissingPrunePackageData>true</AllowMissingPrunePackageData>.
- **Linha do tempo de evolução:**
  - [2026-11-26T00:41:01] Seed inicial registrado a partir do diagnóstico do sistema.
  - [2026-11-26T11:55:43] Evolução automática: Evitar alterações manuais em arquivos de solução e projeto sem validação prévia.

### FAIL-004 — Dependências não registradas no container DI de Program.cs
- **Status:** `active` | **Stack:** `dotnet` | **Categoria:** `missing_di` | **Ocorrências:** 1 | **Recuperações validadas:** 0
- **Projetos afetados:** global
- **Sintoma:** Projeto compila em dotnet build, mas falha ao iniciar ou responder HTTP com 'Unable to resolve service for type'.
- **Causa Raiz:** Falta de registro de dependências no Program.cs, causando falhas em runtime
- **Regra Aprendida:** Registrar todos os serviços, repositórios e UseCases injetados em Program.cs usando AddScoped, AddSingleton ou AddTransient. Validar o registro no smoke test.
- **Linha do tempo de evolução:**
  - [2026-11-26T00:41:01] Seed inicial registrado a partir do diagnóstico do sistema.
  - [2026-11-26T11:55:43] Evolução automática: Executar testes de integração para garantir que todas as dependências sejam resolvidas corretamente.

### FAIL-006 — Python validado só com py_compile deixando passar ImportError/bugs
- **Status:** `active` | **Stack:** `python` | **Categoria:** `runtime_crash` | **Ocorrências:** 1 | **Recuperações validadas:** 0
- **Projetos afetados:** global
- **Sintoma:** Arquivo Python passa na checagem de sintaxe, mas quebra na importação ou execução por imports inválidos e falta de testes.
- **Causa Raiz:** Validação de sintaxe em Python sem teste de imports e execução real
- **Regra Aprendida:** Executar testes automatizados (unittest/pytest) para validar imports e lógica em Python. Usar uma sandbox para execução segura.
- **Linha do tempo de evolução:**
  - [2026-11-26T00:41:01] Seed inicial registrado a partir do diagnóstico do sistema.
  - [2026-11-26T11:55:43] Evolução automática: Garantir que todos os módulos sejam importados e testados antes da entrega.

### FAIL-007 — Rotas do frontend React divergentes dos endpoints do backend
- **Status:** `active` | **Stack:** `react` | **Categoria:** `contract_mismatch` | **Ocorrências:** 1 | **Recuperações validadas:** 0
- **Projetos afetados:** global
- **Sintoma:** Frontend compila em Vite, mas faz requisições para rotas inexistentes ou com payload incompatível com o backend.
- **Causa Raiz:** Desalinhamento entre frontend e backend em relação a contratos de API
- **Regra Aprendida:** Alinhar URLs e métodos HTTP entre frontend/src/services/api.js e os Controllers/rotas do backend conforme o Mapa Mental. Validar o alinhamento antes da integração.
- **Linha do tempo de evolução:**
  - [2026-11-26T00:41:01] Seed inicial registrado a partir do diagnóstico do sistema.
  - [2026-11-26T11:55:43] Evolução automática: Manter documentação atualizada do Mapa Mental para evitar inconsistências.

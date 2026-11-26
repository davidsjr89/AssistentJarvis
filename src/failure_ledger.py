from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable


@dataclass
class FailureEntry:
    """Registro persistente de uma falha observada, sua causa raiz e regra de evolução."""

    id: str
    fingerprint: str
    category: str
    stack: str
    title: str
    symptom: str
    root_cause: str
    prevention_rule: str
    status: str = "active"  # active | recurring | validated
    occurrences: int = 1
    validated_recoveries: int = 0
    projects: list[str] = field(default_factory=list)
    last_evidence: str = ""
    evolution_log: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""


_SEED_ENTRIES: list[dict] = [
    {
        "id": "FAIL-001",
        "fingerprint": "offline_nuget::dotnet::unrestored_package",
        "category": "offline_nuget",
        "stack": "dotnet",
        "title": "PackageReference NuGet sem restore ou desnecessário em .NET Web",
        "symptom": "Falha de restore/build no .NET ao adicionar pacotes externos como Microsoft.Extensions.Http ou Swashbuckle sem necessidade.",
        "root_cause": "Em .NET 10 com Microsoft.NET.Sdk.Web, HttpClient/DI já vêm no framework; adicionar PackageReference sem rodar restore em cache falha na sandbox offline.",
        "prevention_rule": "NUNCA adicione PackageReference desnecessário em .csproj; prefira APIs nativas do .NET 10 SDK (Microsoft.NET.Sdk.Web). Se precisar de pacote NuGet externo, garanta restore prévio.",
        "status": "active",
        "occurrences": 1,
        "projects": ["ai_orchestrator"],
    },
    {
        "id": "FAIL-002",
        "fingerprint": "build_error::dotnet::broken_slnx_or_csproj_sdk",
        "category": "build_error",
        "stack": "dotnet",
        "title": "Destruição do formato .slnx ou remoção do Sdk.Web/.csproj",
        "symptom": "Reescrita do arquivo .slnx para <ProjectGroup>/<Project Include> ou troca de Microsoft.NET.Sdk.Web para Microsoft.NET.Sdk na API.",
        "root_cause": "Ao tentar corrigir erro de compilação, o modelo reescreve arquivos de solução/projeto do zero quebrando convenções do .NET 10.",
        "prevention_rule": "Preserve SEMPRE `<Solution><Project Path=\"...\" /></Solution>` no .slnx, `Microsoft.NET.Sdk.Web` no *.Api.csproj e `<AllowMissingPrunePackageData>true</AllowMissingPrunePackageData>` nos .csproj.",
        "status": "active",
        "occurrences": 1,
        "projects": ["ai_orchestrator"],
    },
    {
        "id": "FAIL-003",
        "fingerprint": "stub_shortcut::dotnet::simulated_code_or_deleted_interface",
        "category": "stub_shortcut",
        "stack": "dotnet",
        "title": "Uso de simulação/stub ou remoção de métodos para forçar compilação",
        "symptom": "Código entregue com '// Simulação', stubs vazios, NotImplementedException ou métodos removidos da interface apenas para passar no build.",
        "root_cause": "Sem gate anti-stub e revisor independente, o modelo simplifica o problema até virar código fictício só para zerar erros de compilação.",
        "prevention_rule": "PROIBIDO entregar código simulado, placeholders, NotImplementedException ou apagar requisitos da interface para fazer compilar. Implemente a lógica real completa.",
        "status": "recurring",
        "occurrences": 2,
        "projects": ["ai_orchestrator"],
    },
    {
        "id": "FAIL-004",
        "fingerprint": "missing_di::dotnet::unregistered_dependency",
        "category": "missing_di",
        "stack": "dotnet",
        "title": "Dependências não registradas no container DI de Program.cs",
        "symptom": "Projeto compila em dotnet build, mas falha ao iniciar ou responder HTTP com 'Unable to resolve service for type'.",
        "root_cause": "Compilação estática não valida o grafo de injeção de dependência em runtime.",
        "prevention_rule": "Todo repositório, serviço e UseCase injetado em Controllers/UseCases DEVE estar registrado em Program.cs (AddScoped/AddSingleton/AddTransient) e validado no smoke test.",
        "status": "active",
        "occurrences": 1,
        "projects": ["global"],
    },
    {
        "id": "FAIL-005",
        "fingerprint": "hallucination::general::claimed_success_with_errors",
        "category": "hallucination",
        "stack": "general",
        "title": "Assistente afirma sucesso após limite de iterações ou falha de check",
        "symptom": "O modelo responde 'pronto/funcionando' mesmo após erros de build ou limite do loop sem revalidar.",
        "root_cause": "Ausência de bloqueio determinístico (fail-closed) na saída do orquestrador.",
        "prevention_rule": "NUNCA declare conclusão ou funcionamento sem evidência real de todos os Quality Gates e aprovação do Revisor Independente.",
        "status": "recurring",
        "occurrences": 2,
        "projects": ["global"],
    },
    {
        "id": "FAIL-006",
        "fingerprint": "runtime_crash::python::import_or_missing_tests",
        "category": "runtime_crash",
        "stack": "python",
        "title": "Python validado só com py_compile deixando passar ImportError/bugs",
        "symptom": "Arquivo Python passa na checagem de sintaxe, mas quebra na importação ou execução por imports inválidos e falta de testes.",
        "root_cause": "py_compile valida apenas AST/sintaxe e não resolve módulos nem executa lógica.",
        "prevention_rule": "Em Python, valide imports reais dos módulos e garanta testes automatizados (unittest/pytest) executados na sandbox.",
        "status": "active",
        "occurrences": 1,
        "projects": ["global"],
    },
    {
        "id": "FAIL-007",
        "fingerprint": "contract_mismatch::react::frontend_api_route_drift",
        "category": "contract_mismatch",
        "stack": "react",
        "title": "Rotas do frontend React divergentes dos endpoints do backend",
        "symptom": "Frontend compila em Vite, mas faz requisições para rotas inexistentes ou com payload incompatível com o backend.",
        "root_cause": "Frontend e backend implementados sem conferência cruzada do mapa mental de contratos.",
        "prevention_rule": "Sempre alinhe URLs e métodos HTTP entre frontend/src/services/api.js e os Controllers/rotas do backend conforme o Mapa Mental.",
        "status": "active",
        "occurrences": 1,
        "projects": ["global"],
    },
]


def _classify_failure_pattern(stage: str, evidence: str, stack: str) -> tuple[str, str, str, str, str]:
    """Classifica determinísticamente uma falha em (category, pattern_key, title, root_cause, prevention_rule)."""
    low = (evidence or "").lower()

    if "msb4006" in low or "dependência circular" in low or "projectreference" in low and "ciclo" in low:
        return (
            "build_error",
            "dotnet_circular_project_reference",
            "Dependência circular entre projetos .csproj (MSB4006)",
            "Dois ou mais .csproj possuem ProjectReference em ciclo (ex.: Application <-> Infrastructure ou Domain -> Application).",
            "Mantenha o grafo DDD estritamente acíclico: Domain (zero ProjectReferences) <- Application <- Infrastructure <- Api.",
        )
    if "nu1101" in low or "nu1301" in low or "unable to find package" in low or "packagereference" in low and "restore" in low:
        return (
            "offline_nuget",
            "nuget_restore_failure",
            "Falha ao restaurar pacote NuGet",
            "Dependência NuGet ausente no cache local ou não restaurada antes do build.",
            "Evite PackageReferences desnecessários; se necessários, execute dotnet restore válido antes do build offline.",
        )
    if "<solution>" in low or ".slnx" in low or "msb" in low and "sdk" in low:
        return (
            "build_error",
            "dotnet_solution_or_csproj_invalid",
            "Estrutura .slnx/.csproj inválida no .NET",
            "Arquivo de solution ou csproj foi alterado fora do formato esperado pelo SDK .NET 10.",
            "Mantenha o XML oficial <Solution> no .slnx e preserve Sdk/AllowMissingPrunePackageData nos .csproj.",
        )
    if "unable to resolve service" in low or "registro di" in low or "addscoped" in low:
        return (
            "missing_di",
            "di_registration_missing",
            "Serviço/UseCase sem registro no container DI",
            "Interface ou classe injetada não registrada em Program.cs.",
            "Registre toda interface/UseCase/Repository em Program.cs e confira no smoke test de inicialização.",
        )
    if any(k in low for k in ("stub", "simulação", "simulacao", "notimplemented", "placeholder", "todo:", "substitua este componente")):
        return (
            "stub_shortcut",
            "incomplete_or_stub_code",
            "Código incompleto, placeholder ou simulação detectada",
            "O modelo deixou trechos simulados, TODOs ou template padrão em vez de implementar a regra real.",
            "Implemente todas as regras e componentes completos; nunca deixe stubs, TODOs ou código simulado em produção.",
        )
    if "gate_smoke" in stage or "smoke" in low or "importerror" in low or "modulenotfounderror" in low:
        return (
            "runtime_crash",
            "startup_or_import_crash",
            "Falha ao inicializar aplicação ou importar módulo",
            "O código compila estaticamente, mas quebra na inicialização por imports, DI ou configuração.",
            "Verifique imports reais, variáveis de ambiente e inicialização da aplicação antes de finalizar.",
        )
    if "gate_tests" in stage or "nenhum teste" in low or "failed" in low and "test" in low:
        return (
            "test_failure",
            "tests_missing_or_failing",
            "Testes automatizados ausentes ou falhando",
            "A implementação não possui suíte de testes válida ou quebrou asserções existentes.",
            "Crie e execute testes automatizados reais cobrindo os fluxos principais e valide 100% de aprovação.",
        )
    if "gate_security_ux" in stage or "segurança" in low or "aria-" in low:
        return (
            "security_ux",
            "security_or_accessibility_violation",
            "Violação de AppSec ou Acessibilidade/UX",
            "Código apresentou padrão inseguro (XSS/eval/CORS/segredo/SQL) ou falta de atributos ARIA/semântica.",
            "Aplique validação/sanitização segura, CORS restrito e acessibilidade ARIA completa em todos os componentes.",
        )
    if "contract_mismatch" in low or "rota" in low and "frontend" in low:
        return (
            "contract_mismatch",
            "api_frontend_mismatch",
            "Desalinhamento de contrato entre camadas/rotas",
            "Endpoints expostos no backend não correspondem aos caminhos chamados no frontend.",
            "Valide no Mapa Mental que todas as rotas da API batem exatamente com os requests do frontend.",
        )
    if "review" in stage or "rejected" in low:
        return (
            "review_rejection",
            "requirements_not_met",
            "Revisor independente reprovou aderência ao pedido",
            "Embora tenha compilado, a entrega não atendeu integralmente ao combinado no plano/pedido.",
            "Antes de encerrar, confira cada item do pedido original e do Mapa Mental contra o diff real.",
        )
    if "timeout" in low or "loop" in low or "excedeu" in low:
        return (
            "timeout_loop",
            "iteration_or_timeout_exhausted",
            "Ciclo esgotou tentativas ou tempo limite",
            "Múltiplas correções sem atacar a causa raiz consumiram o orçamento de iterações.",
            "Leia o erro completo e os arquivos envolvidos antes de editar; corrija a causa raiz em vez de tentar às cegas.",
        )

    short_sig = hashlib.sha1(f"{stage}:{stack}:{low[:160]}".encode("utf-8")).hexdigest()[:8]
    return (
        "build_error" if "build" in stage or "erro" in low else "general_error",
        f"{stage}_{short_sig}",
        f"Falha detectada na etapa {stage} ({stack})",
        "Erro técnico durante validação automatizada que impediu a aprovação da entrega.",
        "Analise a mensagem exata de erro na etapa de verificação e valide novamente na sandbox antes de entregar.",
    )


class FailureLedger:
    """Documento mental persistente de falhas, causas-raiz e evolução contínua do J.A.R.V.I.S."""

    def __init__(self, json_path: Path, markdown_path: Path):
        self.json_path = json_path
        self.markdown_path = markdown_path
        self.entries: list[FailureEntry] = []
        self._load_or_seed()

    def _load_or_seed(self) -> None:
        self.json_path.parent.mkdir(parents=True, exist_ok=True)
        self.markdown_path.parent.mkdir(parents=True, exist_ok=True)
        now = datetime.now().isoformat(timespec="seconds")

        if self.json_path.is_file():
            try:
                raw = json.loads(self.json_path.read_text(encoding="utf-8"))
                self.entries = [FailureEntry(**item) for item in raw.get("entries", [])]
                if not self.markdown_path.is_file():
                    self.render_markdown()
                return
            except Exception:
                pass

        self.entries = []
        for seed in _SEED_ENTRIES:
            entry = FailureEntry(
                id=seed["id"],
                fingerprint=seed["fingerprint"],
                category=seed["category"],
                stack=seed["stack"],
                title=seed["title"],
                symptom=seed["symptom"],
                root_cause=seed["root_cause"],
                prevention_rule=seed["prevention_rule"],
                status=seed.get("status", "active"),
                occurrences=seed.get("occurrences", 1),
                validated_recoveries=0,
                projects=list(seed.get("projects", [])),
                last_evidence="",
                evolution_log=[f"[{now}] Seed inicial registrado a partir do diagnóstico do sistema."],
                created_at=now,
                updated_at=now,
            )
            self.entries.append(entry)
        self._save()

    def _save(self) -> None:
        payload = {
            "version": 1,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "entries": [asdict(e) for e in self.entries],
        }
        tmp = self.json_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.json_path)
        self.render_markdown()

    def _next_id(self) -> str:
        max_n = 0
        for e in self.entries:
            m = re.match(r"FAIL-(\d+)$", e.id)
            if m:
                max_n = max(max_n, int(m.group(1)))
        return f"FAIL-{max_n + 1:03d}"

    def record_failure(
        self,
        *,
        stage: str,
        stack: str,
        project: str,
        evidence: str,
        symptom_override: str | None = None,
        root_cause_override: str | None = None,
        rule_override: str | None = None,
    ) -> FailureEntry:
        """Registra ou atualiza uma falha observada e atualiza o documento mental."""
        norm_stack = (stack or "general").lower()
        cat, pattern_key, title, det_root, det_rule = _classify_failure_pattern(stage, evidence, norm_stack)
        fingerprint = f"{cat}::{norm_stack}::{pattern_key}"
        now = datetime.now().isoformat(timespec="seconds")
        clean_evidence = (evidence or "").strip()[:700]
        symptom = (symptom_override or clean_evidence.splitlines()[0] if clean_evidence else title)[:260]

        for entry in self.entries:
            if entry.fingerprint == fingerprint:
                entry.occurrences += 1
                entry.status = "recurring" if entry.occurrences >= 2 else entry.status
                entry.updated_at = now
                if clean_evidence:
                    entry.last_evidence = clean_evidence
                if project and project not in entry.projects:
                    entry.projects.append(project)
                if root_cause_override:
                    entry.root_cause = root_cause_override
                if rule_override:
                    entry.prevention_rule = rule_override
                entry.evolution_log.append(
                    f"[{now}] Recorrência #{entry.occurrences} em '{project or 'global'}' (etapa: {stage})."
                )
                entry.evolution_log = entry.evolution_log[-15:]
                self._save()
                return entry

        entry = FailureEntry(
            id=self._next_id(),
            fingerprint=fingerprint,
            category=cat,
            stack=norm_stack,
            title=title,
            symptom=symptom,
            root_cause=root_cause_override or det_root,
            prevention_rule=rule_override or det_rule,
            status="active",
            occurrences=1,
            validated_recoveries=0,
            projects=[project] if project else ["global"],
            last_evidence=clean_evidence,
            evolution_log=[f"[{now}] Registrada na etapa '{stage}' no projeto '{project or 'global'}'."],
            created_at=now,
            updated_at=now,
        )
        self.entries.append(entry)
        self._save()
        return entry

    def record_recovery(self, failure_ids: list[str], resolution_note: str) -> None:
        """Marca falhas que foram corrigidas com sucesso na sequência, validando a evolução."""
        if not failure_ids:
            return
        now = datetime.now().isoformat(timespec="seconds")
        changed = False
        id_set = set(failure_ids)
        for entry in self.entries:
            if entry.id in id_set:
                entry.validated_recoveries += 1
                if entry.status == "active":
                    entry.status = "validated"
                entry.updated_at = now
                entry.evolution_log.append(f"[{now}] Recuperação validada: {resolution_note[:240]}")
                entry.evolution_log = entry.evolution_log[-15:]
                changed = True
        if changed:
            self._save()

    def get_relevant_lessons(self, stack: str, prompt: str = "", limit: int = 8) -> list[FailureEntry]:
        """Seleciona as lições mais críticas/relevantes para o stack e pedido atual."""
        norm_stack = (stack or "general").lower()
        low_prompt = (prompt or "").lower()

        def score(entry: FailureEntry) -> tuple[int, int, int]:
            stack_match = 2 if entry.stack == norm_stack else (1 if entry.stack == "general" else 0)
            if norm_stack == "dotnet-react" and entry.stack in {"dotnet", "react"}:
                stack_match = 2
            status_weight = 3 if entry.status == "recurring" else (2 if entry.status == "active" else 1)
            kw_hit = 1 if any(w in low_prompt for w in (entry.category, entry.stack, "teste", "api", "react", ".net")) else 0
            return (stack_match, status_weight, entry.occurrences + kw_hit)

        ranked = sorted(self.entries, key=score, reverse=True)
        return ranked[:limit]

    def format_lessons_for_prompt(self, stack: str, prompt: str = "", limit: int = 8) -> str:
        lessons = self.get_relevant_lessons(stack=stack, prompt=prompt, limit=limit)
        if not lessons:
            return "Nenhuma regra prévia registrada."
        lines = []
        for e in lessons:
            tag = "RECORRENTE" if e.status == "recurring" else e.status.upper()
            lines.append(f"- [{e.id} | {tag} | {e.stack}] {e.prevention_rule}")
        return "\n".join(lines)

    async def evolve_with_reflection(
        self,
        llm_reflect_fn: Callable[[str], Awaitable[str]] | None = None,
    ) -> str:
        """Analisa falhas abertas/recorrentes e refina regras preventivas continuamente."""
        candidates = [e for e in self.entries if e.status in {"recurring", "active"}]
        if not candidates:
            return "Todas as falhas registradas já estão validadas e sem pendências recorrentes."

        now = datetime.now().isoformat(timespec="seconds")
        updated_count = 0

        if llm_reflect_fn is not None:
            digest = "\n".join(
                f"- {e.id} ({e.category}/{e.stack}, ocorrências={e.occurrences}): "
                f"Sintoma={e.symptom} | CausaAtual={e.root_cause} | RegraAtual={e.prevention_rule} | "
                f"Evidência={e.last_evidence[:220]}"
                for e in candidates[:10]
            )
            prompt = (
                "Você é o módulo de auto-evolução do J.A.R.V.I.S. Analise os registros de falhas abaixo e devolva APENAS "
                "JSON válido com a chave 'improvements' (lista de objetos com 'id', 'root_cause', 'prevention_rule', 'note'). "
                "Torne cada prevention_rule objetiva, acionável e verificável em código.\n\n"
                f"FALHAS:\n{digest}"
            )
            try:
                raw = await llm_reflect_fn(prompt)
                m = re.search(r"\{.*\}", raw, re.DOTALL)
                data = json.loads(m.group(0) if m else raw)
                by_id = {e.id: e for e in self.entries}
                for item in data.get("improvements", []):
                    eid = item.get("id")
                    if eid in by_id:
                        entry = by_id[eid]
                        if item.get("root_cause"):
                            entry.root_cause = str(item["root_cause"]).strip()[:400]
                        if item.get("prevention_rule"):
                            entry.prevention_rule = str(item["prevention_rule"]).strip()[:400]
                        note = str(item.get("note") or "Regra refinada pelo ciclo de evolução.").strip()[:240]
                        entry.evolution_log.append(f"[{now}] Evolução automática: {note}")
                        entry.evolution_log = entry.evolution_log[-15:]
                        entry.updated_at = now
                        updated_count += 1
            except Exception:
                pass

        # Consolidação determinística complementar: garante regra explícita para itens muito recorrentes
        for entry in candidates:
            if entry.occurrences >= 3 and "[PRIORIDADE MÁXIMA]" not in entry.prevention_rule:
                entry.prevention_rule = f"[PRIORIDADE MÁXIMA] {entry.prevention_rule}"
                entry.evolution_log.append(f"[{now}] Promovida para PRIORIDADE MÁXIMA após {entry.occurrences} ocorrências.")
                entry.updated_at = now
                updated_count += 1

        self._save()
        return (
            f"Ciclo de evolução concluído: {updated_count} regra(s) refinada(s), "
            f"{len(self.entries)} padrões monitorados em `{self.markdown_path}`."
        )

    def format_summary_for_user(self) -> str:
        total = len(self.entries)
        recurring = [e for e in self.entries if e.status == "recurring"]
        validated = [e for e in self.entries if e.status == "validated"]
        lines = [
            "### 🧠 Documento Mental de Falhas & Evolução",
            f"- **Padrões monitorados:** {total} | **Recorrentes:** {len(recurring)} | **Validados após correção:** {len(validated)}",
            f"- **Arquivo vivo:** `{self.markdown_path}`",
            "",
            "**Regras preventivas prioritárias:**",
        ]
        top = sorted(self.entries, key=lambda e: (e.status == "recurring", e.occurrences), reverse=True)[:8]
        for e in top:
            lines.append(
                f"- **{e.id}** (`{e.stack}/{e.category}`, {e.occurrences}x, status `{e.status}`): "
                f"{e.title} — *Regra:* {e.prevention_rule}"
            )
        lines.append("\nUse `/evoluir` para rodar uma análise de consolidação e refinamento das regras.")
        return "\n".join(lines)

    def render_markdown(self) -> None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        total = len(self.entries)
        recurring = sum(1 for e in self.entries if e.status == "recurring")
        validated = sum(1 for e in self.entries if e.status == "validated")
        active = sum(1 for e in self.entries if e.status == "active")

        lines = [
            "# Documento Mental de Falhas & Evolução Contínua — J.A.R.V.I.S.",
            "",
            f"> Atualizado automaticamente em `{now}` • Fonte estruturada: `data/failure_ledger.json`",
            "",
            "## Resumo Executivo",
            "",
            "| Métrica | Valor |",
            "|---|---|",
            f"| Padrões registrados | {total} |",
            f"| Recorrentes (atenção máxima) | {recurring} |",
            f"| Ativos em monitoramento | {active} |",
            f"| Validados após correção | {validated} |",
            "",
            "## Regras Preventivas Ativas (Injetadas no Planejamento e Revisão)",
            "",
        ]
        ranked = sorted(self.entries, key=lambda e: (e.status == "recurring", e.occurrences), reverse=True)
        for e in ranked:
            lines.append(f"- **[{e.id}] ({e.stack} / {e.category} — `{e.status}`, {e.occurrences}x):** {e.prevention_rule}")

        lines.extend(["", "## Análise Detalhada por Falha (Causa Raiz & Histórico de Evolução)", ""])
        for e in ranked:
            lines.extend([
                f"### {e.id} — {e.title}",
                f"- **Status:** `{e.status}` | **Stack:** `{e.stack}` | **Categoria:** `{e.category}` | **Ocorrências:** {e.occurrences} | **Recuperações validadas:** {e.validated_recoveries}",
                f"- **Projetos afetados:** {', '.join(e.projects) if e.projects else 'global'}",
                f"- **Sintoma:** {e.symptom}",
                f"- **Causa Raiz:** {e.root_cause}",
                f"- **Regra Aprendida:** {e.prevention_rule}",
            ])
            if e.last_evidence:
                snippet = e.last_evidence.replace("```", "'''")
                lines.extend([
                    "- **Última evidência:**",
                    "```text",
                    snippet,
                    "```",
                ])
            if e.evolution_log:
                lines.append("- **Linha do tempo de evolução:**")
                for ev in e.evolution_log[-6:]:
                    lines.append(f"  - {ev}")
            lines.append("")

        self.markdown_path.write_text("\n".join(lines), encoding="utf-8")

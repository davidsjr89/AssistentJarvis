from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass
class MentalMapNode:
    """Nó arquitetural no mapa mental do assistente."""

    id: str
    name: str
    layer: str
    responsibility: str
    target_files: list[str] = field(default_factory=list)
    status: str = "pending"  # pending | in_progress | implemented | verified | failed


@dataclass
class MentalMapEdge:
    """Contrato ou fluxo de dependência entre dois nós do mapa mental."""

    source: str
    target: str
    contract: str


@dataclass
class PlanStep:
    """Passo atômico e verificável do plano de execução."""

    id: str
    description: str
    target_files: list[str] = field(default_factory=list)
    verification: str = ""


@dataclass
class ExecutionPlan:
    """Plano estruturado + Mapa Mental gerado antes de executar qualquer alteração."""

    goal: str
    task_type: str  # coding_new | coding_edit | tool_action | qa_only
    project_name: str = ""
    stack: str = "general"
    context_summary: str = ""
    assumptions: list[str] = field(default_factory=list)
    invariants: list[str] = field(default_factory=list)
    nodes: list[MentalMapNode] = field(default_factory=list)
    edges: list[MentalMapEdge] = field(default_factory=list)
    steps: list[PlanStep] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    applicable_lessons: list[str] = field(default_factory=list)
    created_at: str = ""


@dataclass
class AlignmentReport:
    """Resultado da análise contínua se a implementação segue o Mapa Mental combinado."""

    aligned: bool
    score: int
    implemented_nodes: list[str]
    missing_nodes: list[str]
    missing_files: list[str]
    warnings: list[str]
    feedback_prompt: str


def _extract_json_block(raw_text: str) -> dict:
    txt = (raw_text or "").strip()
    if not txt:
        return {}
    try:
        obj = json.loads(txt)
        return obj if isinstance(obj, dict) else {}
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", txt, re.DOTALL)
    if not m:
        return {}
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else {}
    except json.JSONDecodeError:
        return {}


def _as_str_list(val: object) -> list[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str) and val.strip():
        return [val.strip()]
    return []


def parse_plan_from_llm(
    raw_text: str,
    user_prompt: str,
    default_task_type: str = "qa_only",
    default_stack: str = "general",
    default_project: str = "",
) -> ExecutionPlan:
    """Converte a resposta JSON do planejador em ExecutionPlan seguro com fallback resiliente."""
    data = _extract_json_block(raw_text)
    now = datetime.now().isoformat(timespec="seconds")

    task_type = str(data.get("task_type") or default_task_type).strip().lower()
    if task_type not in {"coding_new", "coding_edit", "tool_action", "qa_only"}:
        task_type = default_task_type

    nodes: list[MentalMapNode] = []
    for idx, n in enumerate(data.get("nodes") or [], start=1):
        if not isinstance(n, dict):
            continue
        nid = re.sub(r"[^a-zA-Z0-9_]", "_", str(n.get("id") or f"node_{idx}")).strip("_") or f"node_{idx}"
        nodes.append(
            MentalMapNode(
                id=nid,
                name=str(n.get("name") or nid).strip(),
                layer=str(n.get("layer") or "core").strip(),
                responsibility=str(n.get("responsibility") or "").strip(),
                target_files=_as_str_list(n.get("target_files")),
                status="pending",
            )
        )

    edges: list[MentalMapEdge] = []
    for ed in data.get("edges") or []:
        if not isinstance(ed, dict):
            continue
        src = str(ed.get("source") or ed.get("from") or "").strip()
        dst = str(ed.get("target") or ed.get("to") or "").strip()
        if src and dst:
            edges.append(
                MentalMapEdge(
                    source=src,
                    target=dst,
                    contract=str(ed.get("contract") or "depende").strip(),
                )
            )

    steps: list[PlanStep] = []
    for idx, st in enumerate(data.get("steps") or [], start=1):
        if isinstance(st, str):
            steps.append(PlanStep(id=f"S{idx}", description=st.strip()))
        elif isinstance(st, dict):
            steps.append(
                PlanStep(
                    id=str(st.get("id") or f"S{idx}"),
                    description=str(st.get("description") or st.get("action") or "").strip(),
                    target_files=_as_str_list(st.get("target_files")),
                    verification=str(st.get("verification") or "").strip(),
                )
            )

    return ExecutionPlan(
        goal=str(data.get("goal") or user_prompt.strip()[:240]).strip(),
        task_type=task_type,
        project_name=str(data.get("project_name") or default_project).strip(),
        stack=str(data.get("stack") or default_stack).strip().lower(),
        context_summary=str(data.get("context_summary") or "").strip(),
        assumptions=_as_str_list(data.get("assumptions")),
        invariants=_as_str_list(data.get("invariants")),
        nodes=nodes,
        edges=edges,
        steps=steps,
        acceptance_criteria=_as_str_list(data.get("acceptance_criteria")),
        applicable_lessons=_as_str_list(data.get("applicable_lessons")),
        created_at=now,
    )


def _safe_mermaid_id(raw_id: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_]", "_", raw_id)
    return clean if clean and clean[0].isalpha() else f"N_{clean}"


def render_mental_map_markdown(plan: ExecutionPlan, alignment: AlignmentReport | None = None) -> str:
    """Renderiza o Mapa Mental e o Plano em Markdown legível com diagrama Mermaid."""
    status_icon = {
        "pending": "⏳",
        "in_progress": "🔧",
        "implemented": "🔨",
        "verified": "✅",
        "failed": "❌",
    }

    lines = [
        f"# Mapa Mental & Plano de Execução — {plan.project_name or 'Tarefa'}",
        "",
        f"> Gerado em `{plan.created_at}` | Tipo: `{plan.task_type}` | Stack: `{plan.stack}`",
        "",
        "## Objetivo",
        plan.goal,
        "",
    ]

    if plan.context_summary:
        lines.extend(["## Contexto Entendido", plan.context_summary, ""])

    if plan.nodes:
        lines.extend(["## Mapa Mental Arquitetural", "", "```mermaid", "flowchart LR"])
        id_map = {n.id: _safe_mermaid_id(n.id) for n in plan.nodes}
        for n in plan.nodes:
            mid = id_map[n.id]
            safe_label = f"{n.name} ({n.layer})".replace('"', "'")
            lines.append(f'    {mid}["{safe_label}"]')
        for e in plan.edges:
            s_id = id_map.get(e.source, _safe_mermaid_id(e.source))
            t_id = id_map.get(e.target, _safe_mermaid_id(e.target))
            safe_c = e.contract.replace('"', "'")[:60]
            lines.append(f'    {s_id} -->|"{safe_c}"| {t_id}')
        lines.extend(["```", ""])

        lines.extend([
            "## Nós & Responsabilidades",
            "",
            "| Nó | Camada | Estado | Arquivos Alvo | Responsabilidade |",
            "|---|---|---|---|---|",
        ])
        for n in plan.nodes:
            ico = status_icon.get(n.status, "⏳")
            files = ", ".join(f"`{f}`" for f in n.target_files) if n.target_files else "-"
            lines.append(f"| **{n.name}** | `{n.layer}` | {ico} `{n.status}` | {files} | {n.responsibility} |")
        lines.append("")

    if plan.invariants:
        lines.append("## Invariantes (Contratos que não podem quebrar)")
        for inv in plan.invariants:
            lines.append(f"- {inv}")
        lines.append("")

    if plan.steps:
        lines.append("## Plano de Passos")
        for st in plan.steps:
            ver = f" *(verificação: {st.verification})*" if st.verification else ""
            lines.append(f"- **{st.id}:** {st.description}{ver}")
        lines.append("")

    if plan.acceptance_criteria:
        lines.append("## Critérios de Aceite")
        for ac in plan.acceptance_criteria:
            lines.append(f"- [ ] {ac}")
        lines.append("")

    if alignment is not None:
        lines.extend([
            "## Alinhamento Atual",
            f"- **Aderência:** {alignment.score}% ({'Alinhado' if alignment.aligned else 'Desvio detectado'})",
        ])
        if alignment.missing_files:
            lines.append(f"- **Arquivos faltantes:** {', '.join(alignment.missing_files)}")
        for w in alignment.warnings:
            lines.append(f"- ⚠️ {w}")
        lines.append("")

    return "\n".join(lines)


def save_project_mental_map(
    plan: ExecutionPlan,
    project_dir: Path,
    alignment: AlignmentReport | None = None,
) -> Path:
    """Persiste o mapa mental JSON e Markdown dentro de `<projeto>/.jarvis/`."""
    jarvis_dir = project_dir / ".jarvis"
    jarvis_dir.mkdir(parents=True, exist_ok=True)
    (jarvis_dir / "mental_map.json").write_text(
        json.dumps(asdict(plan), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path = jarvis_dir / "MENTAL-MAP.md"
    md_path.write_text(render_mental_map_markdown(plan, alignment), encoding="utf-8")
    return md_path


def evaluate_midflight_alignment(
    plan: ExecutionPlan,
    project_dir: Path,
    touched_files: set[str] | None = None,
) -> AlignmentReport:
    """Analisa objetivamente se a execução atual está alinhada ao Mapa Mental e ao plano."""
    touched = touched_files or set()
    implemented_nodes: list[str] = []
    missing_nodes: list[str] = []
    missing_files: list[str] = []
    warnings: list[str] = []

    placeholder_markers = (
        "Substitua este componente pela interface completa",
        "// Camada DDD:",
    )

    if plan.nodes:
        for node in plan.nodes:
            if not node.target_files:
                if node.status in {"implemented", "verified"}:
                    implemented_nodes.append(node.name)
                else:
                    # Nó conceitual sem arquivo específico: considera implementado se houve escritas
                    if touched:
                        node.status = "implemented"
                        implemented_nodes.append(node.name)
                    else:
                        missing_nodes.append(node.name)
                continue

            node_missing = []
            node_placeholder = []
            for rel in node.target_files:
                p = (project_dir / rel.lstrip("/")).resolve()
                if not p.is_file():
                    node_missing.append(rel)
                    missing_files.append(rel)
                else:
                    txt = p.read_text(encoding="utf-8", errors="ignore")
                    if any(m in txt for m in placeholder_markers):
                        node_placeholder.append(rel)

            if node_missing:
                node.status = "in_progress" if len(node_missing) < len(node.target_files) else "pending"
                missing_nodes.append(node.name)
            elif node_placeholder:
                node.status = "in_progress"
                missing_nodes.append(node.name)
                warnings.append(f"Arquivo(s) ainda com placeholder do template em '{node.name}': {', '.join(node_placeholder)}")
            else:
                node.status = "implemented"
                implemented_nodes.append(node.name)
    else:
        # Fallback baseado nos target_files dos passos
        for st in plan.steps:
            for rel in st.target_files:
                p = (project_dir / rel.lstrip("/")).resolve()
                if not p.is_file():
                    missing_files.append(rel)

    # Verifica também se o scaffold App.jsx ainda ficou com texto padrão
    for app_jsx in (project_dir / "src/App.jsx", project_dir / "frontend/src/App.jsx"):
        if app_jsx.is_file() and "Substitua este componente pela interface completa" in app_jsx.read_text(encoding="utf-8", errors="ignore"):
            rel_app = str(app_jsx.relative_to(project_dir))
            if rel_app not in warnings:
                warnings.append(f"`{rel_app}` ainda contém o template padrão sem a UI implementada.")

    total_units = max(len(plan.nodes), len(missing_files) + len(touched), 1)
    if plan.nodes:
        score = int(round((len(implemented_nodes) / len(plan.nodes)) * 100))
    else:
        score = 100 if not missing_files and not warnings else max(20, 100 - 20 * (len(missing_files) + len(warnings)))

    aligned = not missing_nodes and not missing_files and not warnings
    feedback_parts: list[str] = []
    if missing_nodes:
        feedback_parts.append(f"Nós do Mapa Mental ainda incompletos: {', '.join(missing_nodes)}.")
    if missing_files:
        feedback_parts.append(f"Arquivos planejados ainda ausentes: {', '.join(sorted(set(missing_files)))}.")
    if warnings:
        feedback_parts.extend(warnings)

    feedback = (
        "CHECAGEM DE ALINHAMENTO COM O MAPA MENTAL:\n- "
        + "\n- ".join(feedback_parts)
        + "\nContinue implementando até cobrir todos os nós e contratos combinados."
        if feedback_parts
        else "Alinhado com o Mapa Mental."
    )

    return AlignmentReport(
        aligned=aligned,
        score=score,
        implemented_nodes=implemented_nodes,
        missing_nodes=missing_nodes,
        missing_files=sorted(set(missing_files)),
        warnings=warnings,
        feedback_prompt=feedback,
    )

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from failure_ledger import FailureLedger
from mental_map import evaluate_midflight_alignment, parse_plan_from_llm, save_project_mental_map
from orchestrator import AssistantOrchestrator
from project_validator import gate_integrity, validate_project_full


class TestFailureLedger(unittest.TestCase):
    def test_seed_recurrence_recovery_and_evolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ledger = FailureLedger(tmp_path / "ledger.json", tmp_path / "FAILURE-LEDGER.md")
            self.assertGreaterEqual(len(ledger.entries), 7)
            self.assertTrue((tmp_path / "FAILURE-LEDGER.md").is_file())

            first = ledger.record_failure(
                stage="Gate 2 (Build & Análise Estática)",
                stack="python",
                project="proj_a",
                evidence="MISSING_IMPORTS: modulo_inexistente",
            )
            self.assertEqual(first.occurrences, 1)
            self.assertEqual(first.status, "active")

            second = ledger.record_failure(
                stage="Gate 2 (Build & Análise Estática)",
                stack="python",
                project="proj_b",
                evidence="MISSING_IMPORTS: modulo_inexistente",
            )
            self.assertEqual(first.id, second.id)
            self.assertEqual(second.occurrences, 2)
            self.assertEqual(second.status, "recurring")
            self.assertIn("proj_b", second.projects)

            ledger.record_failure(
                stage="Gate 2 (Build & Análise Estática)",
                stack="python",
                project="proj_c",
                evidence="MISSING_IMPORTS: modulo_inexistente",
            )

            async def fake_reflect(_prompt: str) -> str:
                return json.dumps({
                    "improvements": [
                        {
                            "id": first.id,
                            "root_cause": "Import adicionado sem instalar dependência ou erro de caminho.",
                            "prevention_rule": "Valide todos os imports antes de entregar.",
                            "note": "Consolidado via teste.",
                        }
                    ]
                })

            summary = asyncio.run(ledger.evolve_with_reflection(fake_reflect))
            self.assertIn("Ciclo de evolução concluído", summary)
            updated = next(e for e in ledger.entries if e.id == first.id)
            self.assertIn("[PRIORIDADE MÁXIMA]", updated.prevention_rule)

            # Testa recuperação em nova entrada ativa
            fresh = ledger.record_failure(
                stage="Gate 3 (Testes Automatizados)",
                stack="rust",
                project="proj_r",
                evidence="cargo test falhou: assertion failed",
            )
            ledger.record_recovery([fresh.id], "Corrigido cálculo no domínio.")
            fresh_after = next(e for e in ledger.entries if e.id == fresh.id)
            self.assertEqual(fresh_after.status, "validated")
            self.assertEqual(fresh_after.validated_recoveries, 1)


class TestMentalMapAndAlignment(unittest.TestCase):
    def test_parse_mermaid_and_midflight_alignment(self) -> None:
        raw = """```json
        {
          "goal": "API de tarefas com testes",
          "task_type": "coding_new",
          "project_name": "tasks_api",
          "stack": "python",
          "context_summary": "Projeto novo",
          "invariants": ["Sem stubs"],
          "nodes": [
            {"id": "n1", "name": "Domínio", "layer": "domain", "responsibility": "Entidade Task", "target_files": ["src/domain/task.py"]},
            {"id": "n2", "name": "Testes", "layer": "tests", "responsibility": "Testes unitários", "target_files": ["tests/test_task.py"]}
          ],
          "edges": [{"source": "n2", "target": "n1", "contract": "testa Task"}],
          "steps": [{"id": "S1", "description": "Criar entidade", "target_files": ["src/domain/task.py"], "verification": "import ok"}],
          "acceptance_criteria": ["Testes passam"]
        }
        ```"""
        plan = parse_plan_from_llm(raw, "crie uma api de tarefas")
        self.assertEqual(plan.task_type, "coding_new")
        self.assertEqual(len(plan.nodes), 2)

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "src/domain").mkdir(parents=True)
            (proj / "src/domain/task.py").write_text("class Task:\n    pass\n", encoding="utf-8")

            report_partial = evaluate_midflight_alignment(plan, proj, {"src/domain/task.py"})
            self.assertFalse(report_partial.aligned)
            self.assertEqual(report_partial.score, 50)
            self.assertIn("tests/test_task.py", report_partial.missing_files)

            (proj / "tests").mkdir(parents=True)
            (proj / "tests/test_task.py").write_text("import unittest\n", encoding="utf-8")
            report_ok = evaluate_midflight_alignment(plan, proj, {"src/domain/task.py", "tests/test_task.py"})
            self.assertTrue(report_ok.aligned)
            self.assertEqual(report_ok.score, 100)

            md_path = save_project_mental_map(plan, proj, report_ok)
            md_txt = md_path.read_text(encoding="utf-8")
            self.assertIn("```mermaid", md_txt)
            self.assertIn("flowchart LR", md_txt)


class TestProjectValidatorGates(unittest.TestCase):
    def test_python_catches_broken_import_and_stubs_and_missing_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "calc_py"
            (proj / "src").mkdir(parents=True)
            # Código com import quebrado + NotImplementedError (passaria em py_compile antigo!)
            (proj / "src/app.py").write_text(
                "import pacote_fantasma_xyz\n\ndef calc():\n    raise NotImplementedError()\n",
                encoding="utf-8",
            )
            rep_fail = validate_project_full(proj, require_tests=True, require_smoke=True)
            self.assertFalse(rep_fail.passed)
            gate_names_failed = {g.name for g in rep_fail.gates if not g.passed}
            self.assertIn("Gate 1 (Integridade & Anti-Stub)", gate_names_failed)
            self.assertIn("Gate 2 (Build & Análise Estática)", gate_names_failed)
            self.assertIn("Gate 3 (Testes Automatizados)", gate_names_failed)

            # Corrige código e adiciona teste real
            (proj / "src/app.py").write_text(
                "def somar(a: int, b: int) -> int:\n    return a + b\n",
                encoding="utf-8",
            )
            (proj / "tests").mkdir(exist_ok=True)
            (proj / "tests/test_app.py").write_text(
                "import unittest\nfrom src.app import somar\n\nclass T(unittest.TestCase):\n    def test_sum(self):\n        self.assertEqual(somar(2, 3), 5)\n",
                encoding="utf-8",
            )
            rep_ok = validate_project_full(proj, require_tests=True, require_smoke=True)
            self.assertTrue(rep_ok.passed, rep_ok.format_report())

    def test_dotnet_integrity_catches_missing_di_and_broken_slnx(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "demo_net"
            (proj / "src/DemoNet.Api/Controllers").mkdir(parents=True)
            (proj / "src/DemoNet.Domain/Interfaces").mkdir(parents=True)
            (proj / "DemoNet.slnx").write_text("<Solution></Solution>", encoding="utf-8")
            (proj / "src/DemoNet.Api/DemoNet.Api.csproj").write_text(
                '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>',
                encoding="utf-8",
            )
            (proj / "src/DemoNet.Domain/Interfaces/ITaskRepo.cs").write_text(
                "public interface ITaskRepo { }\n", encoding="utf-8"
            )
            (proj / "src/DemoNet.Api/Program.cs").write_text(
                "var builder = WebApplication.CreateBuilder(args);\nvar app = builder.Build();\napp.Run();\n",
                encoding="utf-8",
            )
            (proj / "src/DemoNet.Api/Controllers/TasksController.cs").write_text(
                "public class TasksController { private readonly ITaskRepo _r; public TasksController(ITaskRepo r) { _r = r; } }\n",
                encoding="utf-8",
            )

            g1 = gate_integrity(proj, None)
            self.assertFalse(g1.passed)
            joined = "\n".join(g1.errors)
            self.assertIn("não está listado em 'DemoNet.slnx'", joined)
            self.assertIn("AllowMissingPrunePackageData", joined)
            self.assertIn("Microsoft.NET.Sdk.Web", joined)
            self.assertIn("DI Ausente", joined)

            # Testa detecção de ciclo ProjectReference (.csproj A -> B -> A)
            (proj / "src/DemoNet.Domain/DemoNet.Domain.csproj").write_text(
                '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net10.0</TargetFramework>'
                '<AllowMissingPrunePackageData>true</AllowMissingPrunePackageData></PropertyGroup>'
                '<ItemGroup><ProjectReference Include="..\\DemoNet.Api\\DemoNet.Api.csproj" /></ItemGroup></Project>',
                encoding="utf-8",
            )
            (proj / "src/DemoNet.Api/DemoNet.Api.csproj").write_text(
                '<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup><TargetFramework>net10.0</TargetFramework>'
                '<AllowMissingPrunePackageData>true</AllowMissingPrunePackageData></PropertyGroup>'
                '<ItemGroup><ProjectReference Include="..\\DemoNet.Domain\\DemoNet.Domain.csproj" /></ItemGroup></Project>',
                encoding="utf-8",
            )
            g1_cyc = gate_integrity(proj, None)
            self.assertFalse(g1_cyc.passed)
            self.assertIn("Dependência Circular .NET", "\n".join(g1_cyc.errors))

    def test_dotnet_real_build_and_smoke_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "smoke_net"
            (proj / "src/SmokeNet.Api/Controllers").mkdir(parents=True)
            (proj / "SmokeNet.slnx").write_text(
                '<Solution><Project Path="src/SmokeNet.Api/SmokeNet.Api.csproj" /></Solution>',
                encoding="utf-8",
            )
            (proj / "src/SmokeNet.Api/SmokeNet.Api.csproj").write_text(
                '<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup><TargetFramework>net10.0</TargetFramework>'
                "<Nullable>enable</Nullable><ImplicitUsings>enable</ImplicitUsings>"
                "<AllowMissingPrunePackageData>true</AllowMissingPrunePackageData></PropertyGroup></Project>",
                encoding="utf-8",
            )
            (proj / "src/SmokeNet.Api/Program.cs").write_text(
                "var builder = WebApplication.CreateBuilder(args);\n"
                "builder.Services.AddControllers();\n"
                "var app = builder.Build();\n"
                "app.MapControllers();\n"
                "app.Run();\n",
                encoding="utf-8",
            )
            (proj / "src/SmokeNet.Api/Controllers/PingController.cs").write_text(
                "using Microsoft.AspNetCore.Mvc;\n"
                '[ApiController]\n[Route("api/[controller]")]\n'
                'public class PingController : ControllerBase { [HttpGet] public IActionResult Get() => Ok("pong"); }\n',
                encoding="utf-8",
            )
            rep_ok = validate_project_full(proj, require_tests=False, require_smoke=True)
            self.assertTrue(rep_ok.passed, rep_ok.format_report())

            # Agora provoca crash de startup em runtime (compila, mas explode no Gate 4!)
            (proj / "src/SmokeNet.Api/Program.cs").write_text(
                "var builder = WebApplication.CreateBuilder(args);\n"
                'throw new InvalidOperationException("Falha simulada de DI na inicialização");\n',
                encoding="utf-8",
            )
            rep_crash = validate_project_full(proj, require_tests=False, require_smoke=True)
            self.assertFalse(rep_crash.passed)
            failed_names = {g.name for g in rep_crash.gates if not g.passed}
            self.assertIn("Gate 4 (Smoke Test Runtime)", failed_names)


class TestOrchestratorEndToEnd(unittest.TestCase):
    def _make_orchestrator(self, tmp_path: Path) -> AssistantOrchestrator:
        cfg = {
            "ollama": {
                "base_url": "http://127.0.0.1:11434/v1",
                "model_general": "gemma4:12b",
                "model_code": "qwen3-coder:30b",
                "model_code_fallback": "devstral-small-2:latest",
                "model_planner": "qwen3-coder:30b",
                "model_reviewer": "devstral-small-2:latest",
            },
            "orchestrator": {
                "max_coder_steps": 6,
                "max_repair_cycles": 2,
                "num_ctx": 8192,
                "require_tests_for_code": True,
                "require_smoke_test": True,
            },
            "paths": {
                "workspace": str(tmp_path),
                "socket_path": str(tmp_path / "assistant.sock"),
                "db_path": str(tmp_path / "memory.db"),
                "audit_log": str(tmp_path / "audit.log"),
                "failure_ledger_json": str(tmp_path / "failure_ledger.json"),
                "failure_ledger_md": str(tmp_path / "FAILURE-LEDGER.md"),
            },
        }
        return AssistantOrchestrator(cfg)

    def test_fail_closed_blocks_broken_delivery_and_logs_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            orch = self._make_orchestrator(ws)

            async def fake_run_tool(tname: str, targs: dict, untrusted_seen: bool) -> str:
                proj = ws / targs["project_name"]
                if tname == "create_project":
                    (proj / "src").mkdir(parents=True, exist_ok=True)
                    return f"Estrutura criada em {proj}"
                if tname == "write_project_file":
                    target = proj / targs["rel_path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(targs["content"], encoding="utf-8")
                    return "ok"
                return "ok"

            call_idx = {"n": 0}

            async def fake_chat(model: str, messages: list[dict], **kwargs) -> dict:
                call_idx["n"] += 1
                if kwargs.get("json_mode") and "Arquiteto Planejador" in messages[0]["content"]:
                    return {
                        "message": {
                            "content": json.dumps({
                                "goal": "Criar módulo Python funcional",
                                "task_type": "coding_new",
                                "project_name": "broken_proj",
                                "stack": "python",
                                "nodes": [{"id": "n1", "name": "Core", "layer": "domain", "responsibility": "Soma", "target_files": ["src/core.py"]}],
                                "edges": [],
                                "steps": [{"id": "S1", "description": "Escrever src/core.py", "target_files": ["src/core.py"], "verification": "testes"}],
                                "acceptance_criteria": ["Passar nos testes"],
                            })
                        }
                    }
                # Coder sempre grava stub com NotImplementedError e diz "Funcionou!"
                if call_idx["n"] % 2 == 0:
                    return {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "write_project_file",
                                        "arguments": {
                                            "project_name": "broken_proj",
                                            "rel_path": "src/core.py",
                                            "content": "def calc():\n    raise NotImplementedError()\n",
                                        },
                                    }
                                }
                            ],
                        }
                    }
                return {"message": {"content": "Tudo pronto e funcionando perfeitamente!"}}

            with patch("orchestrator.WORKSPACE", ws), patch.object(orch, "_run_tool", side_effect=fake_run_tool), patch.object(orch, "_ollama_chat", side_effect=fake_chat):
                res = asyncio.run(orch.handle_prompt("crie um sistema python chamado broken_proj"))

            self.assertIn("ENTREGA BLOQUEADA", res["reply"])
            self.assertNotEqual(res["reply"], "Tudo pronto e funcionando perfeitamente!")
            runs = orch.memory.conn.execute("SELECT status, gates_passed FROM task_runs").fetchall()
            self.assertEqual(runs[0][0], "BLOCKED_WITH_ERRORS")
            self.assertEqual(runs[0][1], 0)
            asyncio.run(orch.close())

    def test_self_healing_recovery_and_reviewer_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            orch = self._make_orchestrator(ws)

            async def fake_run_tool(tname: str, targs: dict, untrusted_seen: bool) -> str:
                proj = ws / targs["project_name"]
                if tname == "create_project":
                    (proj / "src").mkdir(parents=True, exist_ok=True)
                    return f"Estrutura criada em {proj}"
                if tname == "write_project_file":
                    target = proj / targs["rel_path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(targs["content"], encoding="utf-8")
                    return "ok"
                return "ok"

            state = {"phase": 0}

            async def fake_chat(model: str, messages: list[dict], **kwargs) -> dict:
                sys_or_user = messages[0]["content"]
                if kwargs.get("json_mode") and "Arquiteto Planejador" in sys_or_user:
                    return {
                        "message": {
                            "content": json.dumps({
                                "goal": "Módulo Python somador testado",
                                "task_type": "coding_new",
                                "project_name": "good_proj",
                                "stack": "python",
                                "nodes": [
                                    {"id": "n1", "name": "Core", "layer": "domain", "responsibility": "Somar", "target_files": ["src/calc.py"]},
                                    {"id": "n2", "name": "Testes", "layer": "tests", "responsibility": "Unit tests", "target_files": ["tests/test_calc.py"]},
                                ],
                                "edges": [],
                                "steps": [{"id": "S1", "description": "Implementar e testar", "target_files": ["src/calc.py", "tests/test_calc.py"], "verification": "unittest"}],
                                "acceptance_criteria": ["somar(2,3)==5"],
                            })
                        }
                    }
                if kwargs.get("json_mode") and "Revisor Independente" in sys_or_user:
                    return {
                        "message": {
                            "content": json.dumps({
                                "verdict": "APPROVED",
                                "alignment_score": 100,
                                "missing_requirements": [],
                                "issues": [],
                                "user_summary": "Sistema `good_proj` implementado e aprovado em todos os testes.",
                            })
                        }
                    }

                state["phase"] += 1
                # Primeira tentativa escreve código com TODO (falha Gate 1 e Gate 3)
                if state["phase"] == 1:
                    return {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "write_project_file",
                                        "arguments": {
                                            "project_name": "good_proj",
                                            "rel_path": "src/calc.py",
                                            "content": "# TODO implementar\ndef somar(a, b):\n    return 0\n",
                                        },
                                    }
                                },
                                {
                                    "function": {
                                        "name": "write_project_file",
                                        "arguments": {
                                            "project_name": "good_proj",
                                            "rel_path": "tests/test_calc.py",
                                            "content": "import unittest\nfrom src.calc import somar\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(somar(2, 3), 5)\n",
                                        },
                                    }
                                },
                            ],
                        }
                    }
                if state["phase"] == 2:
                    return {"message": {"content": "Escrevi os arquivos."}}
                # Na rodada de reparo, corrige o código!
                if state["phase"] == 3:
                    return {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "write_project_file",
                                        "arguments": {
                                            "project_name": "good_proj",
                                            "rel_path": "src/calc.py",
                                            "content": "def somar(a: int, b: int) -> int:\n    return a + b\n",
                                        },
                                    }
                                }
                            ],
                        }
                    }
                return {"message": {"content": "Corrigido."}}

            with patch("orchestrator.WORKSPACE", ws), patch.object(orch, "_run_tool", side_effect=fake_run_tool), patch.object(orch, "_ollama_chat", side_effect=fake_chat):
                res = asyncio.run(orch.handle_prompt("crie um projeto python good_proj para somar"))

            self.assertIn("APPROVED", res["reply"])
            self.assertIn("Quality Gates", res["reply"])
            self.assertIn("Auto-correção aplicada", res["reply"])
            # Verifica que o FailureLedger registrou a falha e validou a recuperação
            validated = [e for e in orch.ledger.entries if e.validated_recoveries > 0]
            self.assertGreaterEqual(len(validated), 1)
            asyncio.run(orch.close())

    def test_slash_commands_failures_and_evolve(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            orch = self._make_orchestrator(ws)
            r1 = asyncio.run(orch.handle_prompt("/falhas"))
            self.assertIn("Documento Mental de Falhas", r1["reply"])

            async def fake_chat(model: str, messages: list[dict], **kwargs) -> dict:
                return {"message": {"content": json.dumps({"improvements": []})}}

            with patch.object(orch, "_ollama_chat", side_effect=fake_chat):
                r2 = asyncio.run(orch.handle_prompt("/evoluir"))
            self.assertIn("Ciclo de evolução concluído", r2["reply"])
            asyncio.run(orch.close())

    def test_cross_model_escalation_to_fallback_coder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            orch = self._make_orchestrator(ws)

            async def fake_run_tool(tname: str, targs: dict, untrusted_seen: bool) -> str:
                proj = ws / targs["project_name"]
                if tname == "create_project":
                    (proj / "src").mkdir(parents=True, exist_ok=True)
                    return f"Estrutura criada em {proj}"
                if tname == "write_project_file":
                    target = proj / targs["rel_path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(targs["content"], encoding="utf-8")
                    return "ok"
                return "ok"

            coder_models_called: list[str] = []

            async def fake_chat(model: str, messages: list[dict], **kwargs) -> dict:
                sys_or_user = messages[0]["content"]
                if kwargs.get("json_mode") and "Arquiteto Planejador" in sys_or_user:
                    return {
                        "message": {
                            "content": json.dumps({
                                "goal": "Módulo Python somador",
                                "task_type": "coding_new",
                                "project_name": "esc_proj",
                                "stack": "python",
                                "nodes": [
                                    {"id": "n1", "name": "Core", "layer": "domain", "responsibility": "Somar", "target_files": ["src/calc.py"]},
                                    {"id": "n2", "name": "Testes", "layer": "tests", "responsibility": "Testes", "target_files": ["tests/test_calc.py"]},
                                ],
                                "edges": [],
                                "steps": [],
                                "acceptance_criteria": ["somar(1,2)==3"],
                            })
                        }
                    }
                if kwargs.get("json_mode") and "Revisor Independente" in sys_or_user:
                    return {
                        "message": {
                            "content": json.dumps({
                                "verdict": "APPROVED",
                                "alignment_score": 100,
                                "missing_requirements": [],
                                "issues": [],
                                "user_summary": "Resolvido após escalação cross-model.",
                            })
                        }
                    }

                coder_models_called.append(model)
                # Enquanto rodar no primário (qwen3-coder:30b), falha escrevendo stub;
                # ao escalar para o fallback (devstral-small-2:latest), corrige!
                if model == "devstral-small-2:latest" and len([m for m in coder_models_called if m == "devstral-small-2:latest"]) == 1:
                    return {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "write_project_file",
                                        "arguments": {
                                            "project_name": "esc_proj",
                                            "rel_path": "src/calc.py",
                                            "content": "def somar(a: int, b: int) -> int:\n    return a + b\n",
                                        },
                                    }
                                },
                                {
                                    "function": {
                                        "name": "write_project_file",
                                        "arguments": {
                                            "project_name": "esc_proj",
                                            "rel_path": "tests/test_calc.py",
                                            "content": "import unittest\nfrom src.calc import somar\n\nclass T(unittest.TestCase):\n    def test_s(self):\n        self.assertEqual(somar(1, 2), 3)\n",
                                        },
                                    }
                                },
                            ],
                        }
                    }
                if model == "qwen3-coder:30b" and not any(m.get("role") == "tool" for m in messages):
                    return {
                        "message": {
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "write_project_file",
                                        "arguments": {
                                            "project_name": "esc_proj",
                                            "rel_path": "src/calc.py",
                                            "content": "def somar(a, b):\n    raise NotImplementedError()\n",
                                        },
                                    }
                                }
                            ],
                        }
                    }
                return {"message": {"content": "Finalizado."}}

            with patch("orchestrator.WORKSPACE", ws), patch.object(orch, "_run_tool", side_effect=fake_run_tool), patch.object(orch, "_ollama_chat", side_effect=fake_chat):
                res = asyncio.run(orch.handle_prompt("crie um projeto python esc_proj"))

            self.assertIn("APPROVED", res["reply"])
            self.assertIn("qwen3-coder:30b", coder_models_called)
            self.assertIn("devstral-small-2:latest", coder_models_called)
            self.assertIn("devstral-small-2:latest", res["model"])
            asyncio.run(orch.close())


if __name__ == "__main__":
    unittest.main()

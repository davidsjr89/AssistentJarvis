from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path

IGNORED_DIRS = {
    ".git",
    ".jarvis",
    "bin",
    "obj",
    "target",
    "node_modules",
    ".venv",
    "__pycache__",
    "dist",
}

CODE_SUFFIXES = {".cs", ".py", ".js", ".jsx", ".ts", ".tsx", ".rs"}


@dataclass
class GateResult:
    """Resultado individual de um Quality Gate determinístico."""

    name: str
    passed: bool
    summary: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    category: str = "build_error"


@dataclass
class ValidationReport:
    """Relatório agregado dos 5 Quality Gates executados no projeto."""

    project_name: str
    stack: str
    passed: bool
    gates: list[GateResult] = field(default_factory=list)

    def first_failed_gate(self) -> GateResult | None:
        for g in self.gates:
            if not g.passed:
                return g
        return None

    def format_report(self) -> str:
        prefix = "" if self.passed else "ERRO DE COMPILAÇÃO/SINTAXE DETECTADO:\n"
        blocks: list[str] = []
        for g in self.gates:
            status = "PASS" if g.passed else "FAIL"
            header = f"[{g.name} -> {status}] {g.summary}"
            if g.errors:
                header += "\n- " + "\n- ".join(g.errors)
            if g.warnings:
                header += "\nAvisos:\n- " + "\n- ".join(g.warnings)
            blocks.append(header)
        if self.passed:
            blocks.append("COMPILAÇÃO/VERIFICAÇÃO OK (todos os Quality Gates aprovados).")
        return prefix + "\n\n".join(blocks)

    def to_dict(self) -> dict:
        return {
            "project_name": self.project_name,
            "stack": self.stack,
            "passed": self.passed,
            "gates": [asdict(g) for g in self.gates],
        }


def run_bwrap(
    proj_dir: Path,
    command: str,
    timeout: int = 120,
    allow_net: bool = False,
    nuget_rw: bool = False,
) -> subprocess.CompletedProcess:
    """Executa um comando isolado dentro de Bubblewrap sobre `proj_dir`."""
    home = Path.home()
    cmd = ["bwrap"]
    for ro in (
        "/usr",
        "/lib",
        "/lib64",
        "/bin",
        "/etc/ssl",
        "/etc/ca-certificates",
        "/etc/hosts",
        "/etc/nsswitch.conf",
        "/etc/ld.so.cache",
        "/etc/ld.so.conf",
        "/etc/ld.so.conf.d",
        "/etc/dotnet",
        "/opt/dotnet",
        "/etc/localtime",
    ):
        if os.path.exists(ro):
            cmd.extend(["--ro-bind", os.path.realpath(ro) if ro in {"/etc/hosts", "/etc/nsswitch.conf"} else ro, ro])

    if allow_net and os.path.exists("/etc/resolv.conf"):
        cmd.extend(["--ro-bind", os.path.realpath("/etc/resolv.conf"), "/etc/resolv.conf"])

    extra_paths = []
    for p in (home / ".rustup", home / ".cargo/bin", home / ".local/bin", home / ".dotnet"):
        if p.exists():
            cmd.extend(["--ro-bind", str(p), str(p)])
            if p.name in ("bin", ".dotnet"):
                extra_paths.append(str(p))

    nuget_cache = home / ".nuget/packages"
    nuget_cache.mkdir(parents=True, exist_ok=True)
    if nuget_rw:
        cmd.extend(["--bind", str(nuget_cache), "/opt/nuget-cache"])
    else:
        cmd.extend(["--ro-bind", str(nuget_cache), "/opt/nuget-cache"])

    npm_cache = home / ".npm"
    npm_cache.mkdir(parents=True, exist_ok=True)
    cmd.extend(["--bind", str(npm_cache), "/tmp/npm-cache"])

    full_path = ":".join(extra_paths + ["/usr/local/bin", "/usr/bin", "/bin"])

    uid_num = os.getuid()
    cmd.extend(
        [
            "--tmpfs",
            "/tmp",
            "--tmpfs",
            "/dev/shm",
            "--tmpfs",
            "/run",
            "--dir",
            f"/run/user/{uid_num}",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--bind",
            str(proj_dir),
            "/workspace",
        ]
    )
    if not allow_net:
        cmd.append("--unshare-net")

    nuget_pkg_env = "/opt/nuget-cache" if nuget_rw else "/tmp/nuget_packages"
    cmd.extend(
        [
            "--die-with-parent",
            "--chdir",
            "/workspace",
            "--setenv",
            "PATH",
            full_path,
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "XDG_RUNTIME_DIR",
            f"/run/user/{uid_num}",
            "--setenv",
            "XDG_CONFIG_HOME",
            "/tmp/.config",
            "--setenv",
            "XDG_CACHE_HOME",
            "/tmp/.cache",
            "--setenv",
            "CARGO_HOME",
            "/tmp/cargo_home",
            "--setenv",
            "DOTNET_CLI_HOME",
            "/tmp/dotnet_home",
            "--setenv",
            "NUGET_PACKAGES",
            nuget_pkg_env,
            "--setenv",
            "NUGET_FALLBACK_PACKAGES",
            "/opt/nuget-cache",
            "--setenv",
            "NUGET_HTTP_CACHE_PATH",
            "/tmp/nuget_http",
            "--setenv",
            "NUGET_PLUGINS_CACHE_PATH",
            "/tmp/nuget_plugins",
            "--setenv",
            "NPM_CONFIG_CACHE",
            "/tmp/npm-cache",
            "--setenv",
            "DOTNET_NOLOGO",
            "1",
            "--setenv",
            "DOTNET_SKIP_FIRST_TIME_EXPERIENCE",
            "1",
            "--setenv",
            "DOTNET_CLI_TELEMETRY_OPTOUT",
            "1",
            "--setenv",
            "DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE",
            "1",
            "--setenv",
            "DOTNET_EnableWriteXorExecute",
            "0",
            "--setenv",
            "DOTNET_CLI_DO_NOT_USE_MSBUILD_SERVER",
            "1",
            "--setenv",
            "MSBUILDDISABLENODEREUSE",
            "1",
        ]
    )
    if (home / ".rustup").exists():
        cmd.extend(["--setenv", "RUSTUP_HOME", str(home / ".rustup")])

    cmd.extend(["/usr/bin/bash", "-c", command])
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def get_head_sha(proj_dir: Path) -> str:
    """Retorna o commit HEAD atual do repositório do projeto ou string vazia."""
    if not (proj_dir / ".git").exists():
        return ""
    res = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=proj_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout.strip() if res.returncode == 0 else ""


def get_diff_summary(proj_dir: Path, base_sha: str = "", max_chars: int = 14000) -> dict:
    """Coleta arquivos alterados e diff real desde `base_sha` para revisão independente."""
    if not (proj_dir / ".git").exists():
        return {"changed_files": [], "status": "", "diff": ""}

    status_res = subprocess.run(
        ["git", "status", "--short"],
        cwd=proj_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    if base_sha:
        names_res = subprocess.run(
            ["git", "diff", "--name-only", base_sha, "HEAD"],
            cwd=proj_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        diff_res = subprocess.run(
            ["git", "diff", base_sha, "HEAD", "--", ".", ":!.jarvis", ":!node_modules", ":!dist", ":!bin", ":!obj"],
            cwd=proj_dir,
            capture_output=True,
            text=True,
            check=False,
        )
    else:
        names_res = subprocess.run(
            ["git", "ls-files"],
            cwd=proj_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        diff_res = subprocess.run(
            ["git", "diff", "HEAD~1", "HEAD", "--", ".", ":!.jarvis"],
            cwd=proj_dir,
            capture_output=True,
            text=True,
            check=False,
        )

    changed = [
        line.strip()
        for line in names_res.stdout.splitlines()
        if line.strip() and not line.strip().startswith(".jarvis/")
    ]
    return {
        "changed_files": changed,
        "status": status_res.stdout.strip(),
        "diff": diff_res.stdout[:max_chars],
    }


def detect_stack(proj: Path) -> str:
    has_dotnet = bool(list(proj.glob("*.slnx")) or list(proj.glob("*.sln")) or [
        p for p in proj.rglob("*.csproj") if not any(part in IGNORED_DIRS for part in p.parts)
    ])
    has_react = (proj / "frontend/package.json").is_file() or (
        (proj / "package.json").is_file() and (proj / "vite.config.js").is_file()
    )
    has_rust = (proj / "Cargo.toml").is_file()
    has_python = any(
        p for p in proj.rglob("*.py") if not any(part in IGNORED_DIRS for part in p.parts)
    )
    if has_dotnet and has_react:
        return "dotnet-react"
    if has_dotnet:
        return "dotnet"
    if has_react:
        return "react"
    if has_rust:
        return "rust"
    if has_python:
        return "python"
    return "general"


def _iter_source_files(proj: Path) -> list[Path]:
    files: list[Path] = []
    for f in sorted(proj.rglob("*")):
        if not f.is_file():
            continue
        rel_parts = f.relative_to(proj).parts
        if any(part in IGNORED_DIRS for part in rel_parts):
            continue
        if f.suffix.lower() in CODE_SUFFIXES:
            files.append(f)
    return files


def _is_test_file(rel: Path) -> bool:
    low = str(rel).lower()
    name = rel.name.lower()
    return (
        "/tests/" in f"/{low}"
        or low.startswith("tests/")
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name.endswith("tests.cs")
        or name.endswith("test.cs")
        or ".test." in name
        or ".spec." in name
    )


def _find_frontend_dir(proj: Path) -> Path | None:
    if (proj / "frontend/package.json").is_file():
        return proj / "frontend"
    if (proj / "package.json").is_file() and (proj / "vite.config.js").is_file():
        return proj
    return None


def _check_dotnet_integrity(proj: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    slnx_files = sorted(proj.glob("*.slnx"))
    csprojs = [
        p
        for p in sorted(proj.rglob("*.csproj"))
        if not any(part in IGNORED_DIRS for part in p.parts)
    ]

    if slnx_files:
        slnx = slnx_files[0]
        slnx_txt = slnx.read_text(encoding="utf-8", errors="ignore")
        try:
            root = ET.fromstring(slnx_txt)
            if root.tag != "Solution":
                errors.append(f"Arquivo {slnx.name} deve ter raiz <Solution>, encontrado <{root.tag}>.")
            listed = {
                (elem.attrib.get("Path") or "").replace("\\", "/").lstrip("./")
                for elem in root.findall(".//Project")
            }
            for cp in csprojs:
                rel_cp = str(cp.relative_to(proj)).replace("\\", "/")
                if rel_cp not in listed:
                    errors.append(f"Projeto '{rel_cp}' existe no disco mas não está listado em '{slnx.name}'.")
        except ET.ParseError as exc:
            errors.append(f"XML inválido em {slnx.name}: {exc}")

    deps: dict[Path, list[Path]] = {}
    for cp in csprojs:
        cp_txt = cp.read_text(encoding="utf-8", errors="ignore")
        rel_cp = cp.relative_to(proj)
        if "AllowMissingPrunePackageData" not in cp_txt:
            errors.append(f"{rel_cp} precisa conter <AllowMissingPrunePackageData>true</AllowMissingPrunePackageData>.")
        if cp.name.endswith(".Api.csproj") and 'Sdk="Microsoft.NET.Sdk.Web"' not in cp_txt:
            prog = cp.parent / "Program.cs"
            if prog.is_file() and "WebApplication" in prog.read_text(encoding="utf-8", errors="ignore"):
                errors.append(f"{rel_cp} usa WebApplication em Program.cs mas perdeu Sdk=\"Microsoft.NET.Sdk.Web\".")
        refs: list[Path] = []
        for m in re.finditer(r'<ProjectReference\s+Include="([^"]+)"', cp_txt):
            ref_path = (cp.parent / m.group(1).replace("\\", "/")).resolve()
            refs.append(ref_path)
        deps[cp.resolve()] = refs

    # Detecta referências circulares entre .csproj antes de invocar MSBuild (MSB4006)
    visiting: set[Path] = set()
    visited: set[Path] = set()

    def _find_cycle(node: Path, path: list[Path]) -> list[Path] | None:
        visiting.add(node)
        for nxt in deps.get(node, []):
            if nxt in visiting:
                idx = path.index(nxt) if nxt in path else 0
                return path[idx:] + [nxt]
            if nxt not in visited and nxt in deps:
                cyc = _find_cycle(nxt, path + [nxt])
                if cyc:
                    return cyc
        visiting.remove(node)
        visited.add(node)
        return None

    for cp_node in deps:
        if cp_node not in visited:
            cycle = _find_cycle(cp_node, [cp_node])
            if cycle:
                chain = " -> ".join(p.name for p in cycle)
                errors.append(
                    f"[Dependência Circular .NET] Ciclo de ProjectReference detectado ({chain}). "
                    "Mantenha a direção acíclica: Domain (sem refs) <- Application <- Infrastructure <- Api."
                )
                break

    # Verifica registros de DI para interfaces do próprio projeto
    all_cs = [f for f in _iter_source_files(proj) if f.suffix.lower() == ".cs" and not _is_test_file(f.relative_to(proj))]
    project_interfaces: set[str] = set()
    di_text_parts: list[str] = []
    for cs in all_cs:
        txt = cs.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r"\binterface\s+(I[A-Z][A-Za-z0-9_]*)\b", txt):
            project_interfaces.add(m.group(1))
        if cs.name == "Program.cs" or "DependencyInjection" in cs.name or "ServiceCollection" in txt:
            di_text_parts.append(txt)

    di_combined = "\n".join(di_text_parts)
    if project_interfaces and di_combined:
        for cs in all_cs:
            if "Controllers" not in cs.parts and "UseCases" not in cs.parts:
                continue
            txt = cs.read_text(encoding="utf-8", errors="ignore")
            for iface in project_interfaces:
                if re.search(rf"\b{re.escape(iface)}\b\s+[a-zA-Z_]", txt) and iface not in di_combined:
                    errors.append(
                        f"[DI Ausente] Interface `{iface}` injetada em {cs.relative_to(proj)} "
                        f"não está registrada em Program.cs."
                    )

    return errors, warnings


def _check_fullstack_route_contract(proj: Path, fe_dir: Path) -> list[str]:
    """Confere se rotas /api/... chamadas no React possuem controller correspondente no backend."""
    warnings: list[str] = []
    ctrl_files = [
        f
        for f in _iter_source_files(proj)
        if f.suffix.lower() == ".cs" and "Controllers" in f.parts
    ]
    if not ctrl_files:
        return warnings

    backend_prefixes: set[str] = set()
    for cf in ctrl_files:
        txt = cf.read_text(encoding="utf-8", errors="ignore")
        ctrl_stem = re.sub(r"Controller$", "", cf.stem).lower()
        for m in re.finditer(r'\[Route\("([^"]+)"\)\]', txt):
            route = m.group(1).lower().replace("[controller]", ctrl_stem).strip("/")
            parts = route.split("/")
            if len(parts) >= 2 and parts[0] == "api":
                backend_prefixes.add(parts[1])
            elif parts:
                backend_prefixes.add(parts[0])
        for m in re.finditer(r'\[Http(?:Get|Post|Put|Delete|Patch)\("([^"]+)"\)\]', txt):
            seg = m.group(1).lower().strip("/").split("/")[0]
            if seg and not seg.startswith("{"):
                backend_prefixes.add(seg)

    if not backend_prefixes:
        return warnings

    fe_files = list((fe_dir / "src").rglob("*.js")) + list((fe_dir / "src").rglob("*.jsx"))
    for ff in fe_files:
        txt = ff.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r"""(?:apiRequest|fetch)\s*\(\s*['"`](/api/)?([a-zA-Z0-9_-]+)""", txt):
            prefix = m.group(2).lower()
            if prefix not in backend_prefixes:
                warnings.append(
                    f"[Contrato API↔React] {ff.relative_to(proj)} chama rota '/{prefix}' "
                    f"que não corresponde aos controllers detectados ({sorted(backend_prefixes)})."
                )
    return warnings


def gate_integrity(proj: Path, fe_dir: Path | None) -> GateResult:
    """Gate 1: Detecta stubs, simulações, código incompleto e quebras estruturais."""
    errors: list[str] = []
    warnings: list[str] = []

    stub_patterns = [
        (re.compile(r"\bNotImplementedException\b|\bNotImplementedError\b|\btodo!\s*\(|\bunimplemented!\s*\("), "Lança NotImplemented/todo! em vez de implementação real."),
        (re.compile(r"//\s*(?:simula[çc][ãa]o|placeholder|stub|exemplo de estrutura)", re.IGNORECASE), "Comentário indica código simulado/placeholder em produção."),
        (re.compile(r"#\s*(?:simula[çc][ãa]o|placeholder|stub)\b", re.IGNORECASE), "Comentário indica código simulado/placeholder em produção."),
        (re.compile(r"(?://|#)\s*TODO\b", re.IGNORECASE), "Marcador TODO deixado no código de produção."),
        (re.compile(r"Substitua este componente pela interface completa"), "Template padrão App.jsx não foi substituído pela UI real."),
    ]
    empty_catch_re = re.compile(r"\bcatch\s*\([^)]*\)\s*\{\s*\}|\bexcept(?:\s+[^:]+)?:\s*\n\s*pass\b")

    for f in _iter_source_files(proj):
        rel = f.relative_to(proj)
        if _is_test_file(rel):
            continue
        txt = f.read_text(encoding="utf-8", errors="ignore")
        for pat, desc in stub_patterns:
            if pat.search(txt):
                errors.append(f"[Anti-Stub] {rel}: {desc}")
                break
        if empty_catch_re.search(txt):
            warnings.append(f"[Tratamento de Erro] {rel}: bloco catch/except vazio engolindo exceções.")

    dotnet_errs, dotnet_warns = _check_dotnet_integrity(proj)
    errors.extend(dotnet_errs)
    warnings.extend(dotnet_warns)

    if fe_dir is not None:
        for req in ("package.json", "index.html", "vite.config.js", "src/main.jsx", "src/App.jsx"):
            if not (fe_dir / req).is_file():
                errors.append(f"Arquivo obrigatório ausente no frontend: {req}")
        src_fe = fe_dir / "src"
        if src_fe.is_dir():
            for js_file in src_fe.rglob("*.js"):
                txt = js_file.read_text(encoding="utf-8", errors="ignore")
                if re.search(r"return\s*\(\s*<[A-Za-z]", txt):
                    errors.append(f"{js_file.relative_to(proj)} contém JSX com extensão .js — salve como .jsx.")
            for css_file in src_fe.rglob("*.css"):
                css_txt = css_file.read_text(encoding="utf-8", errors="ignore")
                if css_txt.count("{") != css_txt.count("}"):
                    errors.append(
                        f"CSS inválido em {css_file.relative_to(proj)}: chaves desbalanceadas "
                        f"({css_txt.count('{')} vs {css_txt.count('}')})."
                    )
        warnings.extend(_check_fullstack_route_contract(proj, fe_dir))

    passed = len(errors) == 0
    return GateResult(
        name="Gate 1 (Integridade & Anti-Stub)",
        passed=passed,
        summary="Estrutura, contratos e código completos." if passed else f"{len(errors)} falha(s) de integridade/stub.",
        errors=errors,
        warnings=warnings,
        category="stub_shortcut" if any("Anti-Stub" in e for e in errors) else "build_error",
    )


def _python_import_check(proj: Path) -> tuple[bool, str]:
    """Verifica imports reais dos módulos Python dentro da sandbox."""
    py_files = [
        f
        for f in _iter_source_files(proj)
        if f.suffix.lower() == ".py" and not _is_test_file(f.relative_to(proj))
    ]
    if not py_files:
        return True, ""

    # Verifica sintaxe de tudo e resolve imports declarados via AST + importlib.util.find_spec
    modules_to_check: set[str] = set()
    for pf in py_files:
        try:
            tree = ast.parse(pf.read_text(encoding="utf-8", errors="ignore"), filename=str(pf))
        except SyntaxError as exc:
            return False, f"SyntaxError em {pf.relative_to(proj)}:{exc.lineno}: {exc.msg}"
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    modules_to_check.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules_to_check.add(node.module)

    if not modules_to_check:
        return True, ""

    py_bin = "/workspace/.venv/bin/python" if (proj / ".venv/bin/python").is_file() else "python3"
    mod_list_json = json.dumps(sorted(modules_to_check))
    check_script = (
        "import importlib.util, json, sys; "
        "sys.path[:0] = ['/workspace', '/workspace/src']; "
        f"mods = json.loads({mod_list_json!r}); "
        "missing = []; "
        "\nfor m in mods:\n"
        "  top = m.split('.')[0]\n"
        "  try:\n"
        "    if importlib.util.find_spec(m) is None and importlib.util.find_spec(top) is None:\n"
        "      missing.append(m)\n"
        "  except Exception as e:\n"
        "    missing.append(f'{m} ({e})')\n"
        "if missing:\n"
        "  print('MISSING_IMPORTS:' + ', '.join(missing), file=sys.stderr)\n"
        "  sys.exit(1)\n"
    )
    res = run_bwrap(proj, f"{py_bin} -c {json.dumps(check_script)}", timeout=45, allow_net=False)
    if res.returncode != 0:
        return False, (res.stderr or res.stdout).strip()
    return True, ""


def gate_build(proj: Path, fe_dir: Path | None) -> GateResult:
    """Gate 2: Compila backends (.NET, Rust, Python) e gera bundle de produção do frontend."""
    errors: list[str] = []
    summaries: list[str] = []
    category = "build_error"

    # 1. .NET
    slnx_files = sorted(proj.glob("*.slnx"))
    sln_files = sorted(proj.glob("*.sln"))
    csprojs = [
        p for p in sorted(proj.rglob("*.csproj")) if not any(part in IGNORED_DIRS for part in p.parts)
    ]
    if slnx_files or sln_files or csprojs:
        target_rel = (
            slnx_files[0].relative_to(proj)
            if slnx_files
            else (sln_files[0].relative_to(proj) if sln_files else csprojs[0].relative_to(proj))
        )
        try:
            # Tenta restore offline usando cache local; se faltar pacote (ex.: targeting pack/NuGet), restaura com rede no cache persistente
            rest = run_bwrap(
                proj,
                f"dotnet restore '{target_rel}' --source /opt/nuget-cache --nologo --disable-build-servers -p:NuGetAudit=false",
                timeout=60,
                allow_net=False,
            )
            if rest.returncode != 0:
                rest = run_bwrap(
                    proj,
                    f"dotnet restore '{target_rel}' --nologo --disable-build-servers -m:1",
                    timeout=120,
                    allow_net=True,
                    nuget_rw=True,
                )

            if rest.returncode != 0:
                category = "offline_nuget"
                errors.append(
                    f"dotnet restore '{target_rel}' falhou (exit {rest.returncode}):\n"
                    f"{(rest.stdout + '\n' + rest.stderr).strip()[:2400]}"
                )
            else:
                bld = run_bwrap(
                    proj,
                    f"dotnet build '{target_rel}' --no-restore --nologo --disable-build-servers -m:1 /p:UseSharedCompilation=false",
                    timeout=120,
                    allow_net=False,
                )
                if bld.returncode == 0:
                    summaries.append(f"dotnet build {target_rel} OK")
                else:
                    errors.append(
                        f"dotnet build '{target_rel}' falhou (exit {bld.returncode}):\n"
                        f"{(bld.stdout + '\n' + bld.stderr).strip()[:2800]}"
                    )
        except subprocess.TimeoutExpired:
            errors.append("dotnet build excedeu tempo limite (120s).")

    # 2. Rust
    if (proj / "Cargo.toml").is_file():
        try:
            res = run_bwrap(proj, "cargo check --color never", timeout=90, allow_net=False)
            if res.returncode == 0:
                summaries.append("cargo check OK")
            else:
                errors.append(f"cargo check falhou:\n{(res.stdout + '\n' + res.stderr).strip()[:2400]}")
        except subprocess.TimeoutExpired:
            errors.append("cargo check excedeu tempo limite (90s).")

    # 3. Python (compileall + imports reais + ruff se disponível)
    py_files = [f for f in _iter_source_files(proj) if f.suffix.lower() == ".py"]
    if py_files:
        try:
            comp = run_bwrap(
                proj,
                "find . -maxdepth 5 -name '*.py' ! -path './.venv/*' -exec python3 -m py_compile {} +",
                timeout=45,
                allow_net=False,
            )
            if comp.returncode != 0:
                errors.append(f"Python py_compile falhou:\n{comp.stderr.strip()[:2000]}")
            else:
                imp_ok, imp_err = _python_import_check(proj)
                if not imp_ok:
                    category = "runtime_crash"
                    errors.append(f"Python import check falhou:\n{imp_err[:2000]}")
                else:
                    summaries.append("Python compile + imports OK")
        except subprocess.TimeoutExpired:
            errors.append("Verificação Python excedeu tempo limite.")

    # 4. Frontend React+Vite
    if fe_dir is not None:
        fe_rel = fe_dir.relative_to(proj)
        cd_prefix = "" if str(fe_rel) == "." else f"cd '{fe_rel}' && "
        fe_ok = True
        if not (fe_dir / "node_modules").is_dir():
            try:
                inst = run_bwrap(
                    proj,
                    f"{cd_prefix}npm install --prefer-offline --no-audit --no-fund",
                    timeout=180,
                    allow_net=True,
                )
                if inst.returncode != 0:
                    fe_ok = False
                    errors.append(f"npm install falhou:\n{(inst.stdout + '\n' + inst.stderr).strip()[:2400]}")
            except subprocess.TimeoutExpired:
                fe_ok = False
                errors.append("npm install excedeu tempo limite (180s).")

        if fe_ok:
            try:
                bld = run_bwrap(proj, f"{cd_prefix}npm run build", timeout=90, allow_net=False)
                dist_index = fe_dir / "dist/index.html"
                if bld.returncode != 0 or not dist_index.is_file():
                    errors.append(f"npm run build falhou:\n{(bld.stdout + '\n' + bld.stderr).strip()[:2400]}")
                else:
                    summaries.append(f"Vite build -> {fe_dir.relative_to(proj)}/dist OK")
            except subprocess.TimeoutExpired:
                errors.append("npm run build excedeu tempo limite (90s).")

    passed = len(errors) == 0
    return GateResult(
        name="Gate 2 (Build & Análise Estática)",
        passed=passed,
        summary="; ".join(summaries) if summaries and passed else (f"{len(errors)} erro(s) de build." if errors else "Nenhum compilador aplicável."),
        errors=errors,
        category=category,
    )


def gate_tests(proj: Path, fe_dir: Path | None, require_tests: bool = True) -> GateResult:
    """Gate 3: Executa testes automatizados reais na sandbox."""
    errors: list[str] = []
    warnings: list[str] = []
    summaries: list[str] = []
    ran_any_suite = False

    # 1. .NET Tests
    test_csprojs = [
        p
        for p in sorted(proj.rglob("*.csproj"))
        if not any(part in IGNORED_DIRS for part in p.parts)
        and ("test" in p.stem.lower() or "tests" in [part.lower() for part in p.parts])
    ]
    if test_csprojs:
        ran_any_suite = True
        for tcp in test_csprojs:
            rel = tcp.relative_to(proj)
            try:
                res = run_bwrap(
                    proj,
                    f"dotnet test '{rel}' --no-build --nologo --disable-build-servers -m:1 /p:UseSharedCompilation=false",
                    timeout=120,
                    allow_net=False,
                )
                out = (res.stdout + "\n" + res.stderr).strip()
                if res.returncode != 0:
                    errors.append(f"dotnet test {rel} falhou:\n{out[:2400]}")
                elif "no test is available" in out.lower() or re.search(r"\btotal:\s*0\b", out, re.IGNORECASE):
                    errors.append(f"dotnet test {rel} executou 0 testes:\n{out[:1200]}")
                else:
                    summaries.append(f"dotnet test {rel} OK")
            except subprocess.TimeoutExpired:
                errors.append(f"dotnet test {rel} excedeu tempo limite (120s).")

    # 2. Python Tests
    py_test_files = [f for f in _iter_source_files(proj) if f.suffix.lower() == ".py" and _is_test_file(f.relative_to(proj))]
    if py_test_files:
        ran_any_suite = True
        has_pytest = (proj / ".venv/bin/pytest").is_file()
        cmd = "/workspace/.venv/bin/pytest -q" if has_pytest else "python3 -m unittest discover -v"
        if not has_pytest and (proj / "tests").is_dir():
            cmd = "python3 -m unittest discover -s tests -v"
        try:
            res = run_bwrap(proj, cmd, timeout=90, allow_net=False)
            out = (res.stdout + "\n" + res.stderr).strip()
            if res.returncode != 0:
                errors.append(f"Testes Python falharam:\n{out[:2400]}")
            elif not has_pytest and "Ran 0 tests" in out:
                errors.append("Nenhum teste Python foi descoberto/executado ('Ran 0 tests').")
            else:
                summaries.append(f"Testes Python OK ({len(py_test_files)} arquivo(s))")
        except subprocess.TimeoutExpired:
            errors.append("Testes Python excederam tempo limite (90s).")

    # 3. Rust Tests
    if (proj / "Cargo.toml").is_file():
        rs_has_tests = any(
            "#[test]" in f.read_text(encoding="utf-8", errors="ignore")
            for f in _iter_source_files(proj)
            if f.suffix.lower() == ".rs"
        )
        if rs_has_tests:
            ran_any_suite = True
            try:
                res = run_bwrap(proj, "cargo test --color never", timeout=120, allow_net=False)
                if res.returncode != 0:
                    errors.append(f"cargo test falhou:\n{(res.stdout + '\n' + res.stderr).strip()[:2400]}")
                else:
                    summaries.append("cargo test OK")
            except subprocess.TimeoutExpired:
                errors.append("cargo test excedeu tempo limite (120s).")

    # 4. Node / React Test script (quando configurado)
    if fe_dir is not None and (fe_dir / "package.json").is_file():
        try:
            pkg = json.loads((fe_dir / "package.json").read_text(encoding="utf-8"))
            test_cmd = (pkg.get("scripts") or {}).get("test", "")
            if test_cmd and "no test specified" not in test_cmd:
                ran_any_suite = True
                fe_rel = fe_dir.relative_to(proj)
                cd_prefix = "" if str(fe_rel) == "." else f"cd '{fe_rel}' && "
                res = run_bwrap(proj, f"{cd_prefix}npm test -- --watchAll=false", timeout=90, allow_net=False)
                if res.returncode != 0:
                    errors.append(f"npm test falhou:\n{(res.stdout + '\n' + res.stderr).strip()[:2000]}")
                else:
                    summaries.append("npm test OK")
        except Exception:
            pass

    if not ran_any_suite and require_tests:
        stack = detect_stack(proj)
        if stack in {"dotnet", "dotnet-react", "python", "rust"}:
            errors.append(
                f"Nenhum teste automatizado encontrado para stack '{stack}'. "
                "Crie testes reais (ex.: tests/test_*.py em Python, projeto *Tests.csproj em .NET ou #[test] em Rust)."
            )
        else:
            warnings.append("Projeto puramente frontend/estático sem script de teste configurado.")

    passed = len(errors) == 0
    return GateResult(
        name="Gate 3 (Testes Automatizados)",
        passed=passed,
        summary="; ".join(summaries) if summaries and passed else (errors[0].splitlines()[0] if errors else "Sem testes exigidos."),
        errors=errors,
        warnings=warnings,
        category="test_failure",
    )


def gate_smoke(proj: Path, fe_dir: Path | None) -> GateResult:
    """Gate 4: Smoke test real de inicialização/bundle na sandbox."""
    errors: list[str] = []
    summaries: list[str] = []

    # 1. .NET Web API startup smoke test (detecta falhas de DI e bootstrap em runtime!)
    api_csprojs = [
        p
        for p in sorted(proj.rglob("*.csproj"))
        if not any(part in IGNORED_DIRS for part in p.parts)
        and 'Sdk="Microsoft.NET.Sdk.Web"' in p.read_text(encoding="utf-8", errors="ignore")
    ]
    for api_cp in api_csprojs:
        dll_candidates = sorted((api_cp.parent / "bin").rglob(f"{api_cp.stem}.dll"))
        if not dll_candidates:
            continue
        dll_rel = dll_candidates[0].relative_to(proj)
        smoke_cmd = (
            f"ASPNETCORE_URLS=http://127.0.0.1:15987 dotnet '/workspace/{dll_rel}' >/tmp/smoke.out 2>/tmp/smoke.err & "
            "PID=$!; "
            "for i in $(seq 1 25); do "
            "  if ! kill -0 $PID 2>/dev/null; then "
            "    wait $PID; EC=$?; cat /tmp/smoke.out /tmp/smoke.err; exit $EC; "
            "  fi; "
            "  if python3 -c \"import socket; s=socket.create_connection(('127.0.0.1', 15987), 0.2); s.close()\" 2>/dev/null; then "
            "    kill $PID 2>/dev/null; wait $PID 2>/dev/null || true; echo SMOKE_PORT_OK; exit 0; "
            "  fi; "
            "  sleep 0.25; "
            "done; "
            "kill $PID 2>/dev/null; wait $PID 2>/dev/null || true; "
            "cat /tmp/smoke.out /tmp/smoke.err; exit 1"
        )
        try:
            res = run_bwrap(proj, smoke_cmd, timeout=20, allow_net=False)
            if res.returncode == 0 and "SMOKE_PORT_OK" in res.stdout:
                summaries.append(f"API {api_cp.stem} subiu e abriu porta HTTP sem crash")
            else:
                errors.append(
                    f"Smoke test da API {api_cp.stem} falhou ao iniciar:\n"
                    f"{(res.stdout + '\n' + res.stderr).strip()[:2000]}"
                )
        except subprocess.TimeoutExpired:
            errors.append(f"Smoke test da API {api_cp.stem} travou na inicialização.")

    # 2. Bundle React dist/ integrity
    if fe_dir is not None:
        dist_dir = fe_dir / "dist"
        dist_index = dist_dir / "index.html"
        if not dist_index.is_file():
            errors.append("dist/index.html ausente após build.")
        else:
            html_txt = dist_index.read_text(encoding="utf-8", errors="ignore")
            assets = re.findall(r'(?:src|href)=["\'](\.?/assets/[^"\']+)["\']', html_txt)
            missing_assets = [
                a for a in assets if not (dist_dir / a.lstrip("./")).is_file() or (dist_dir / a.lstrip("./")).stat().st_size == 0
            ]
            if missing_assets:
                errors.append(f"Assets referenciados no dist/index.html estão ausentes/vazios: {missing_assets}")
            else:
                summaries.append("Bundle dist/ íntegro")

    passed = len(errors) == 0
    return GateResult(
        name="Gate 4 (Smoke Test Runtime)",
        passed=passed,
        summary="; ".join(summaries) if summaries and passed else (errors[0].splitlines()[0] if errors else "Smoke test OK."),
        errors=errors,
        category="runtime_crash",
    )


def gate_security_ux(proj: Path, fe_dir: Path | None) -> GateResult:
    """Gate 5: Auditoria de Segurança (AppSec) e Acessibilidade/UX."""
    errors: list[str] = []
    secret_re = re.compile(
        r"""(?i)\b(password|passwd|secret|api_key|apikey|token|connectionstring)\b\s*[:=]\s*["'][^"']{8,}["']"""
    )
    sql_concat_re = re.compile(
        r"""(?:f["']\s*(?:SELECT|INSERT|UPDATE|DELETE)\b[^"']*\{|\$["']\s*(?:SELECT|INSERT|UPDATE|DELETE)\b[^"']*\{)""",
        re.IGNORECASE,
    )

    for f in _iter_source_files(proj):
        rel = f.relative_to(proj)
        if _is_test_file(rel):
            continue
        txt = f.read_text(encoding="utf-8", errors="ignore")
        if "dangerouslySetInnerHTML" in txt:
            errors.append(f"[Segurança] dangerouslySetInnerHTML em {rel}.")
        if re.search(r"\beval\s*\(", txt) and f.suffix.lower() in {".js", ".jsx", ".ts", ".tsx", ".py"}:
            errors.append(f"[Segurança] Uso de eval() em {rel}.")
        if "new Function(" in txt and f.suffix.lower() in {".js", ".jsx", ".ts", ".tsx"}:
            errors.append(f"[Segurança] Uso de new Function() em {rel}.")
        if "AllowAnyOrigin()" in txt:
            errors.append(f"[Segurança] Política CORS AllowAnyOrigin() em {rel}.")
        if secret_re.search(txt) and "example" not in f.name.lower():
            errors.append(f"[Segurança] Possível segredo hardcoded em {rel}.")
        if sql_concat_re.search(txt):
            errors.append(f"[Segurança] Possível SQL concatenado/interpolado em {rel}. Use queries parametrizadas.")

    if fe_dir is not None and (fe_dir / "src").is_dir():
        jsx_files = list((fe_dir / "src").rglob("*.jsx")) + list((fe_dir / "src").rglob("*.tsx"))
        combined_jsx = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in jsx_files)
        if combined_jsx and not re.search(r"\b(aria-label|aria-live|role=|htmlFor=)", combined_jsx):
            errors.append(
                "[UX/Acessibilidade] Nenhum atributo ARIA/semântico encontrado no React (aria-label, aria-live, htmlFor)."
            )

    passed = len(errors) == 0
    return GateResult(
        name="Gate 5 (Segurança & UX)",
        passed=passed,
        summary="Sem vulnerabilidades ou falhas de acessibilidade." if passed else f"{len(errors)} falha(s) de AppSec/UX.",
        errors=errors,
        category="security_ux",
    )


def validate_project_full(
    proj_dir: Path,
    require_tests: bool = True,
    require_smoke: bool = True,
) -> ValidationReport:
    """Executa o pipeline completo de Quality Gates no projeto informado."""
    stack = detect_stack(proj_dir)
    fe_dir = _find_frontend_dir(proj_dir)

    gates: list[GateResult] = [
        gate_integrity(proj_dir, fe_dir),
        gate_build(proj_dir, fe_dir),
        gate_tests(proj_dir, fe_dir, require_tests=require_tests),
    ]
    if require_smoke:
        gates.append(gate_smoke(proj_dir, fe_dir))
    gates.append(gate_security_ux(proj_dir, fe_dir))

    passed = all(g.passed for g in gates)
    return ValidationReport(
        project_name=proj_dir.name,
        stack=stack,
        passed=passed,
        gates=gates,
    )

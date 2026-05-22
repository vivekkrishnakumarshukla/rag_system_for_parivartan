from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from rich.console import Console

from ..config import Settings, require_api_keys, ConfigError
from ..llm import DeepSeekClient
from ..utils.fs import ensure_dir

console = Console()

REPAIR_SYSTEM = """
You are a senior Playwright TypeScript repair agent.
Given TypeScript compiler output and file contents, return JSON patches.
Rules:
- Output valid JSON only.
- Do not rewrite unrelated files.
- Preserve the generated framework structure.
- Fix TypeScript syntax/import/type errors.
Schema:
{
  "patches": [
    {"path": "tests/example.spec.ts", "content": "full corrected file content"}
  ],
  "summary": "what was fixed"
}
""".strip()


def repair_playwright(workspace: str | Path, output_dir: str | Path, settings: Settings) -> dict[str, Any]:
    output_dir = Path(output_dir)
    if not output_dir.exists():
        raise FileNotFoundError(output_dir)

    result = run_typecheck(output_dir)
    if result["returncode"] == 0:
        console.print("[green]TypeScript typecheck passed. No repair needed.[/green]")
        return {"status": "passed", "details": result}

    if settings.offline_mode:
        console.print("[yellow]Typecheck failed, but offline mode cannot call LLM repair.[/yellow]")
        return {"status": "failed_offline", "details": result}

    require_api_keys(settings, need_chat=True, need_embeddings=False)
    files = collect_repair_context(output_dir)
    user = f"""
TypeScript command failed.

COMMAND OUTPUT:
{result['stdout']}
{result['stderr']}

FILES:
{json.dumps(files, indent=2, ensure_ascii=False)}
""".strip()
    llm = DeepSeekClient(settings)
    response = llm.chat_json(REPAIR_SYSTEM, user)
    patches = response.get("patches", [])
    for patch in patches:
        rel = str(patch.get("path", "")).replace("\\", "/")
        content = patch.get("content", "")
        if not rel or not content:
            continue
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise ValueError(f"Unsafe patch path: {rel}")
        path = output_dir / rel
        ensure_dir(path.parent)
        path.write_text(content, encoding="utf-8")
    second = run_typecheck(output_dir)
    status = "repaired" if second["returncode"] == 0 else "still_failing"
    console.print(f"[bold]{status}[/bold]")
    return {"status": status, "first": result, "second": second, "summary": response.get("summary")}


def run_typecheck(output_dir: Path) -> dict[str, Any]:
    cmd = ["npm", "run", "typecheck"]
    try:
        proc = subprocess.run(cmd, cwd=output_dir, text=True, capture_output=True, timeout=120)
        return {"returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
    except FileNotFoundError:
        return {"returncode": 127, "stdout": "", "stderr": "npm not found. Install Node.js first."}
    except subprocess.TimeoutExpired as exc:
        return {"returncode": 124, "stdout": exc.stdout or "", "stderr": exc.stderr or "Timeout running npm run typecheck"}


def collect_repair_context(output_dir: Path) -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    for pattern in ["src/**/*.ts", "tests/**/*.ts", "playwright.config.ts", "package.json", "tsconfig.json"]:
        for p in output_dir.glob(pattern):
            if p.is_file():
                files.append({"path": str(p.relative_to(output_dir)).replace("\\", "/"), "content": p.read_text(encoding="utf-8")[:20000]})
    return files

import os
import re
from urllib import request as urllib_request
from urllib.error import HTTPError, URLError

SCRIPT_REPAIR_SYSTEM = """
You are a senior Playwright TypeScript framework repair agent.
Repair one generated Playwright spec/page/support slice at a time.
Return valid JSON only using this schema:
{
  "patches": [{"path": "relative/path.ts", "content": "full corrected file content"}],
  "summary": "brief fix summary",
  "risk": "low|medium|high"
}
Rules:
- Preserve the NL-first generated structure: tests, src/pages, src/fixtures, src/support, test-data.
- Do not add Selenium, WebDriver, TestNG, Java, JDBC Java code, PageFactory, or @FindBy APIs.
- Use reusable page methods and Playwright-native locators/helpers.
- Do not inline page-object logic into specs when it belongs in src/pages/*.ts.
- Keep YAML/JSON test data access through src/fixtures/testData.ts.
- Keep API/DB access through fixtures/support clients only.
""".strip()


def repair_playwright_scripts(
    workspace: str | Path,
    output_dir: str | Path,
    settings: Settings,
    *,
    provider: str = "deepseek",
    model: str | None = None,
    spec: str | Path | None = None,
    max_files: int = 1,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Copilot-like one-by-one repair for generated Playwright scripts.

    The command first runs project checks, chooses one or a few relevant spec/page
    files, then asks the selected LLM provider for full-file patches.
    """
    workspace = Path(workspace)
    output_dir = Path(output_dir)
    if not output_dir.exists():
        raise FileNotFoundError(output_dir)

    diagnostics = run_framework_checks(output_dir)
    selected = select_repair_files(output_dir, diagnostics, spec=spec, max_files=max_files)
    context = collect_targeted_context(output_dir, selected)
    report_path = output_dir / "source-map" / "script-repair-report.json"
    ensure_dir(report_path.parent)

    if settings.offline_mode:
        report = {"status": "diagnostic_only", "provider": provider, "selectedFiles": selected, "diagnostics": diagnostics, "patchesApplied": 0}
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report

    prompt = json.dumps({
        "diagnostics": diagnostics,
        "selectedFiles": selected,
        "files": context,
        "workspaceReports": load_workspace_reports(workspace, output_dir),
    }, indent=2, ensure_ascii=False)

    response = call_repair_llm(settings, provider=provider, model=model, user_prompt=prompt)
    patches = response.get("patches", []) if isinstance(response, dict) else []
    applied: list[str] = []
    for patch in patches:
        rel = str(patch.get("path", "")).replace("\\", "/").strip()
        content = str(patch.get("content", ""))
        if not rel or not content:
            continue
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise ValueError(f"Unsafe patch path: {rel}")
        if dry_run:
            continue
        target = output_dir / rel
        ensure_dir(target.parent)
        target.write_text(content, encoding="utf-8")
        applied.append(rel)

    after = run_framework_checks(output_dir) if not dry_run and applied else diagnostics
    report = {
        "status": "patched" if applied else "no_patch_written",
        "provider": provider,
        "model": model or effective_repair_model(settings, provider),
        "selectedFiles": selected,
        "patchesApplied": applied,
        "summary": response.get("summary") if isinstance(response, dict) else None,
        "dryRun": dry_run,
        "before": diagnostics,
        "after": after,
    }
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def run_framework_checks(output_dir: Path) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    commands = [
        ["npm", "run", "check:fixtures"],
        ["npm", "run", "typecheck"],
        ["npm", "run", "check:playwright"],
    ]
    for cmd in commands:
        try:
            proc = subprocess.run(cmd, cwd=output_dir, text=True, capture_output=True, timeout=180)
            checks.append({"command": " ".join(cmd), "returncode": proc.returncode, "stdout": proc.stdout[-6000:], "stderr": proc.stderr[-6000:]})
        except Exception as exc:
            checks.append({"command": " ".join(cmd), "returncode": 999, "stdout": "", "stderr": str(exc)})
    return {"status": "passed" if all(c["returncode"] == 0 for c in checks) else "failed", "checks": checks}


def select_repair_files(output_dir: Path, diagnostics: dict[str, Any], *, spec: str | Path | None, max_files: int) -> list[str]:
    selected: list[str] = []
    if spec:
        rel = str(spec).replace("\\", "/")
        rel = rel[2:] if rel.startswith("./") else rel
        if (output_dir / rel).exists():
            selected.append(rel)
    text = json.dumps(diagnostics)
    for match in re.findall(r"((?:tests|src|tools)/[^\s:'\"]+?\.ts)", text):
        rel = match.replace("\\", "/")
        if (output_dir / rel).exists() and rel not in selected:
            selected.append(rel)
        if len(selected) >= max_files:
            break
    if not selected:
        for path in sorted((output_dir / "tests").rglob("*.spec.ts"))[:max_files]:
            selected.append(str(path.relative_to(output_dir)).replace("\\", "/"))
    return selected[:max(1, max_files)]


def collect_targeted_context(output_dir: Path, selected: list[str]) -> list[dict[str, str]]:
    files: list[dict[str, str]] = []
    add_paths: list[Path] = []
    for rel in selected:
        p = output_dir / rel
        if p.exists():
            add_paths.append(p)
            text = p.read_text(encoding="utf-8", errors="ignore")
            for cls in re.findall(r"new\s+([A-Za-z_$][\w$]*)\s*\(", text):
                page = output_dir / "src" / "pages" / f"{cls}.ts"
                if page.exists():
                    add_paths.append(page)
    for common in [
        output_dir / "src" / "fixtures" / "testFixtures.ts",
        output_dir / "src" / "fixtures" / "testData.ts",
        output_dir / "src" / "support" / "semanticActions.ts",
        output_dir / "playwright.config.ts",
        output_dir / "tsconfig.json",
    ]:
        if common.exists():
            add_paths.append(common)
    seen: set[str] = set()
    for p in add_paths:
        rel = str(p.relative_to(output_dir)).replace("\\", "/")
        if rel in seen:
            continue
        seen.add(rel)
        files.append({"path": rel, "content": p.read_text(encoding="utf-8", errors="ignore")[:30000]})
    return files


def load_workspace_reports(workspace: Path, output_dir: Path) -> dict[str, Any]:
    reports: dict[str, Any] = {}
    for path in [
        workspace / "migration-contract.json",
        workspace / "strict-nl-validation-report.json",
        output_dir / "source-map" / "strict-playwright-validation-report.json",
        output_dir / "source-map" / "page-method-coupling-report.json",
        output_dir / "source-map" / "spec-call-coupling-report.json",
    ]:
        if path.exists():
            try:
                reports[path.name] = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
    return reports


def effective_repair_model(settings: Settings, provider: str) -> str:
    provider = provider.lower()
    if os.getenv("REPAIR_MODEL"):
        return os.getenv("REPAIR_MODEL", "")
    if provider == "openai":
        return os.getenv("OPENAI_CHAT_MODEL", "gpt-4.1-mini")
    if provider == "qwen":
        return os.getenv("QWEN_MODEL", "qwen-plus")
    if provider == "claude":
        return os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest")
    if provider == "custom":
        return os.getenv("REPAIR_MODEL", settings.deepseek_model)
    return settings.deepseek_model


def call_repair_llm(settings: Settings, *, provider: str, model: str | None, user_prompt: str) -> dict[str, Any]:
    provider = (provider or "deepseek").lower()
    model_name = model or effective_repair_model(settings, provider)
    if provider == "claude" and not os.getenv("REPAIR_BASE_URL"):
        return call_anthropic_repair(model_name, user_prompt)
    base_url, api_key = repair_openai_compatible_endpoint(settings, provider)
    if not api_key:
        raise ConfigError(f"Missing API key for repair provider '{provider}'. Set REPAIR_API_KEY or provider-specific key in .env.")
    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url=base_url)
    response = client.chat.completions.create(
        model=model_name,
        messages=[{"role": "system", "content": SCRIPT_REPAIR_SYSTEM}, {"role": "user", "content": user_prompt}],
        temperature=0.05,
        response_format={"type": "json_object"},
        max_tokens=8192,
    )
    return json.loads(response.choices[0].message.content or "{}")


def repair_openai_compatible_endpoint(settings: Settings, provider: str) -> tuple[str | None, str]:
    if os.getenv("REPAIR_BASE_URL") or os.getenv("REPAIR_API_KEY"):
        return os.getenv("REPAIR_BASE_URL") or settings.deepseek_base_url, os.getenv("REPAIR_API_KEY") or ""
    if provider == "openai":
        return None, settings.openai_api_key
    if provider == "qwen":
        return os.getenv("QWEN_BASE_URL", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"), os.getenv("QWEN_API_KEY", "")
    if provider == "custom":
        return os.getenv("REPAIR_BASE_URL", settings.deepseek_base_url), os.getenv("REPAIR_API_KEY", settings.deepseek_api_key)
    # deepseek default
    return settings.deepseek_base_url, settings.deepseek_api_key


def call_anthropic_repair(model_name: str, user_prompt: str) -> dict[str, Any]:
    api_key = os.getenv("ANTHROPIC_API_KEY", "")
    if not api_key:
        raise ConfigError("Missing ANTHROPIC_API_KEY for --provider claude. Alternatively route Claude through an OpenAI-compatible gateway via REPAIR_BASE_URL/REPAIR_API_KEY.")
    payload = json.dumps({
        "model": model_name,
        "max_tokens": 8192,
        "temperature": 0.05,
        "system": SCRIPT_REPAIR_SYSTEM,
        "messages": [{"role": "user", "content": user_prompt}],
    }).encode("utf-8")
    req = urllib_request.Request(
        os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com/v1").rstrip("/") + "/messages",
        data=payload,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib_request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Anthropic repair request failed: HTTP {exc.code}: {body[:1000]}") from exc
    except URLError as exc:
        raise RuntimeError(f"Anthropic repair request failed: {exc}") from exc
    text = ""
    for part in data.get("content", []) or []:
        if part.get("type") == "text":
            text += str(part.get("text") or "")
    return json.loads(text[text.find("{"): text.rfind("}") + 1] if "{" in text and "}" in text else text or "{}")

import asyncio
import json
import os
import tomllib
from pathlib import Path

from orchestrator import AssistantOrchestrator

APP_DIR = Path.home() / "Projetos/AssistentJarvis"
CONFIG = tomllib.loads((APP_DIR / "config.toml").read_text(encoding="utf-8"))
SOCKET_PATH = Path(os.path.expanduser(CONFIG["paths"]["socket_path"]))


async def main() -> None:
    if SOCKET_PATH.exists():
        SOCKET_PATH.unlink()

    orchestrator = AssistantOrchestrator(CONFIG)
    await orchestrator.start()

    async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            data = await reader.read()
            if not data:
                return
            req = json.loads(data.decode("utf-8"))
            result = await orchestrator.handle_prompt(
                req.get("prompt", ""),
                images=req.get("images") or [],
            )
            writer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
            await writer.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                err = json.dumps({"model": "error", "reply": f"Erro interno: {e}"}).encode("utf-8")
                writer.write(err)
                await writer.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = await asyncio.start_unix_server(handle_client, path=str(SOCKET_PATH))
    os.chmod(SOCKET_PATH, 0o600)
    print(f"J.A.R.V.I.S. ativo em {SOCKET_PATH} ({len(orchestrator.ollama_tools)} ferramentas MCP)", flush=True)

    try:
        async with server:
            await server.serve_forever()
    finally:
        await orchestrator.close()


if __name__ == "__main__":
    asyncio.run(main())

"""Build a self-contained Claude Desktop MCP bundle for this Studio instance."""
import asyncio
import io
import json
from importlib.resources import files
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from . import __version__


def about_studio() -> dict:
    """what the connector tells Claude while the Studio is closed: the same instructions and tools the open one gives"""
    from mcp.shared.version import SUPPORTED_PROTOCOL_VERSIONS
    from .mcp import server
    tools = asyncio.run(server.list_tools())
    return {"protocolVersions": list(SUPPORTED_PROTOCOL_VERSIONS), "serverInfo": {"name": server.name, "version": __version__},
            "instructions": server.instructions,
            "tools": [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools]}


def build(host: str, port: int) -> bytes:
    address = "[::1]" if host in ("::", "::1") else "127.0.0.1"
    url = f"http://{address}:{port}/mcp/"
    manifest = {
        "manifest_version": "0.3",
        "name": "tonefx-studio",
        "display_name": "ToneFX VFX Studio",
        "version": __version__,
        "description": "Crie, edite, compile e teste efeitos de guitarra no ToneFX VFX Studio local.",
        "long_description": "Conecta o Claude Desktop ao Studio neste computador. Mantenha o Studio aberto durante o uso. A publicação dos efeitos é feita na interface do Studio.",
        "author": {"name": "ToneFX", "url": "https://tonefx-hub.com"},
        "homepage": "https://tonefx-hub.com",
        "license": "AGPL-3.0-or-later",
        "server": {
            "type": "node",
            "entry_point": "server/connector.cjs",
            "mcp_config": {
                "command": "node",
                "args": ["${__dirname}/server/connector.cjs"],
                "env": {"TONEFX_STUDIO_URL": "${user_config.studio_url}"},
            },
        },
        "tools_generated": True,
        "compatibility": {"platforms": ["darwin", "win32", "linux"], "runtimes": {"node": ">=18.0.0"}},
        "user_config": {
            "studio_url": {
                "type": "string", "title": "Endereço do Studio",
                "description": "Use o endereço preenchido. Se mudar a porta do Studio, atualize este endereço.",
                "default": url, "required": True,
            },
        },
    }
    result = io.BytesIO()
    with ZipFile(result, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        bundle.writestr("server/connector.cjs", (files("tonefx_studio") / "desktop" / "connector.cjs").read_bytes())
        bundle.writestr("server/studio.json", json.dumps(about_studio(), ensure_ascii=False))
        bundle.writestr("README.md", f"""# ToneFX VFX Studio para Claude Desktop

1. No Claude Desktop, abra Configurações → Aplicativo para desktop. Vá até o final da página e, em Extensões, clique em Gerenciar.
   Em Configurações avançadas, clique em Instalar extensão, escolha tonefx-studio.mcpb e confirme.
   "Fazer upload de plugin" é outra tela e não aceita este arquivo.
2. Mantenha o endereço preenchido ({url}) e ative a extensão.
3. Deixe o Studio aberto no mesmo computador e inicie uma conversa nova no Claude.
4. Peça: “Use o tonefx-studio para criar um overdrive para a GP-150, compile e teste.”

Não é necessário instalar Node.js nem editar arquivos de configuração.
Se a porta do Studio mudar, atualize o endereço nas configurações da extensão.
""")
    return result.getvalue()


if __name__ == "__main__":
    import argparse
    from .config import HOST, PORT
    parser = argparse.ArgumentParser(description="Create the Claude Desktop extension")
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--out", type=Path, default=Path("dist/tonefx-studio.mcpb"))
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(build(args.host, args.port))
    print(args.out.resolve())

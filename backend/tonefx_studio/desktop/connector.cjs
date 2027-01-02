// MCP transport bridge: Claude Desktop's stdio <-> the Studio's stateless HTTP endpoint.
// Uses only the Node.js runtime included with Claude Desktop.
const fs = require('node:fs');
const path = require('node:path');
const readline = require('node:readline');

const address = process.env.TONEFX_STUDIO_URL;
let endpoint;
try {
  endpoint = new URL(address);
  if (endpoint.protocol !== 'http:' || !['127.0.0.1', 'localhost', '[::1]'].includes(endpoint.hostname)
      || endpoint.pathname !== '/mcp/' || endpoint.username || endpoint.password || endpoint.search || endpoint.hash) {
    throw new Error('invalid endpoint');
  }
} catch {
  console.error('O endereço do ToneFX Studio deve ser local, por exemplo http://127.0.0.1:8160/mcp/.');
  process.exit(1);
}

// What the Studio answers about itself, saved when this package was made. Claude asks for the tools once, when it starts: if the
// Studio was closed at that moment it would go without them until restarted. With this it knows the tools, and a call made
// while the Studio is closed says to open it.
let saved = null;
try { saved = JSON.parse(fs.readFileSync(path.join(__dirname, 'studio.json'), 'utf8')); } catch { /* an incomplete package */ }

function closed(message) {
  if (!saved) return null;
  switch (message.method) {
    case 'initialize': {
      const asked = message.params?.protocolVersion;
      protocolVersion = saved.protocolVersions.includes(asked) ? asked : saved.protocolVersions.at(-1);
      return { protocolVersion, capabilities: { tools: {} }, serverInfo: saved.serverInfo, instructions: saved.instructions };
    }
    case 'tools/list': return { tools: saved.tools };
    case 'ping': return {};
    case 'tools/call': return { isError: true, content: [{ type: 'text', text:
      `The ToneFX Studio is closed (no answer at ${endpoint.origin}). Ask the person to open the ToneFX VFX Studio app on this computer, `
      + 'then call the tool again: no restart is needed. If it is open, its port may have changed: check the address in the extension settings.' }] };
    default: return null;
  }
}

let protocolVersion;
const active = new Set();
const reply = message => process.stdout.write(JSON.stringify(message) + '\n');
const input = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });

async function forward(line) {
  let message;
  try {
    message = JSON.parse(line);
  } catch {
    reply({ jsonrpc: '2.0', id: null, error: { code: -32700, message: 'JSON inválido.' } });
    return;
  }
  const hasId = message && typeof message === 'object' && Object.hasOwn(message, 'id');
  const controller = new AbortController();
  active.add(controller);
  const timer = setTimeout(() => controller.abort(), 660000);
  try {
    const headers = {
      'Content-Type': 'application/json',
      'Accept': 'application/json, text/event-stream',
      'x-tonefx-studio': '1',
    };
    if (protocolVersion) headers['MCP-Protocol-Version'] = protocolVersion;
    const response = await fetch(endpoint, {
      method: 'POST', headers, body: line, signal: controller.signal, redirect: 'error',
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    if (response.status === 202 || response.status === 204) return;
    const result = await response.json();
    if (message.method === 'initialize' && result.result?.protocolVersion) {
      protocolVersion = result.result.protocolVersion;
    }
    if (hasId) reply(result);
  } catch {
    const detail = `Não foi possível conectar ao ToneFX Studio em ${endpoint.origin}. Abra o Studio e confira o endereço nas configurações da extensão.`;
    const result = hasId && !controller.signal.aborted ? closed(message) : null;
    if (result) reply({ jsonrpc: '2.0', id: message.id, result });
    else if (hasId) reply({ jsonrpc: '2.0', id: message.id, error: { code: -32000, message: detail } });
    else console.error(detail);
  } finally {
    clearTimeout(timer);
    active.delete(controller);
  }
}

input.on('line', line => {
  if (line.trim()) void forward(line);
});
input.on('close', () => {
  for (const controller of active) controller.abort();
});
process.stdout.on('error', () => process.exit(0));

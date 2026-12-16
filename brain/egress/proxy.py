"""Proxy de sortie du brain : seules les connexions HTTPS (CONNECT) vers les hôtes de la liste blanche passent.

Le conteneur deepvale-brain est sur un réseau Docker interne, sans route vers l'extérieur ; ce proxy est son seul
chemin de sortie. Aucune requête HTTP en clair, aucun autre port que 443, aucun déchiffrement : le proxy relaie des
octets chiffrés après avoir vérifié le nom d'hôte demandé. Chaque connexion acceptée ou refusée est journalisée
(hôte et décision seulement).
"""
import asyncio
import os
import sys
import time

ALLOW_FILE = os.environ.get("EGRESS_ALLOW", "/etc/egress/allow.txt")
PORT = int(os.environ.get("EGRESS_PORT", "3128"))
MAX_CONN = 64
IDLE_S = 600


def load_allow():
    hosts = set()
    with open(ALLOW_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip().lower()
            if line:
                hosts.add(line)
    return hosts


ALLOW = load_allow()
_active = 0


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}", flush=True)


async def pipe(reader, writer):
    try:
        while True:
            data = await asyncio.wait_for(reader.read(65536), IDLE_S)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (asyncio.TimeoutError, ConnectionError, OSError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def handle(reader, writer):
    global _active
    if _active >= MAX_CONN:
        writer.close()
        return
    _active += 1
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 15)
        first = head.split(b"\r\n", 1)[0].decode("latin-1")
        parts = first.split()
        if len(parts) != 3 or parts[0] != "CONNECT":
            log(f"refus (pas CONNECT) : {first[:60]!r}")
            writer.write(b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            return
        host, _, port = parts[1].rpartition(":")
        host = host.strip("[]").lower()
        if port != "443" or host not in ALLOW:
            log(f"refus : {host}:{port}")
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            return
        try:
            up_r, up_w = await asyncio.wait_for(asyncio.open_connection(host, 443), 15)
        except (OSError, asyncio.TimeoutError) as e:
            log(f"échec de connexion : {host} ({type(e).__name__})")
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            return
        log(f"accepté : {host}")
        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await writer.drain()
        await asyncio.gather(pipe(reader, up_w), pipe(up_r, writer))
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, OSError):
        pass
    finally:
        _active -= 1
        try:
            writer.close()
        except Exception:
            pass


async def main():
    server = await asyncio.start_server(handle, "0.0.0.0", PORT, limit=16384)
    log(f"proxy de sortie sur :{PORT}, hôtes autorisés : {', '.join(sorted(ALLOW))}")
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    if not ALLOW:
        sys.exit("liste blanche vide")
    asyncio.run(main())

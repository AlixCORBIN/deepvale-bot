"""Coupure de l'IA au proxy : plus aucune connexion tant que le repère existe, réouverture seule ensuite. Tout reste sur la boucle locale."""
import asyncio
import importlib
import socket


def test_coupure_et_reouverture(tmp_path, monkeypatch):
    allow, off = tmp_path / "allow.txt", tmp_path / "OFF"
    allow.write_text("exemple.invalid\n")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    for k, v in (("EGRESS_ALLOW", allow), ("EGRESS_OFF", off), ("EGRESS_PORT", port), ("EGRESS_CHECK_S", "0.05")):
        monkeypatch.setenv(k, str(v))
    import proxy
    importlib.reload(proxy)
    real = asyncio.open_connection

    async def play():
        async def echo(r, w):
            while d := await r.read(100):
                w.write(d)
        up = await asyncio.start_server(echo, "127.0.0.1", 0)
        upport = up.sockets[0].getsockname()[1]

        async def fake(host, p, **k):
            return await real("127.0.0.1", upport if host == "exemple.invalid" else p, **k)
        monkeypatch.setattr(proxy.asyncio, "open_connection", fake)
        task = asyncio.create_task(proxy.main())
        await asyncio.sleep(0.2)
        r, w = await real("127.0.0.1", port)
        w.write(b"CONNECT exemple.invalid:443 HTTP/1.1\r\n\r\n")
        assert b"200" in await r.readuntil(b"\r\n\r\n")
        w.write(b"salut")
        assert await r.read(5) == b"salut"
        off.write_text("x")                              # la connexion en cours tombe, plus aucune n'est acceptée
        try:
            assert await asyncio.wait_for(r.read(5), 2) == b""
        except ConnectionError:
            pass
        await asyncio.sleep(0.1)
        try:
            await real("127.0.0.1", port)
            raise AssertionError("le proxy écoute encore")
        except ConnectionRefusedError:
            pass
        off.unlink()
        await asyncio.sleep(0.2)
        _, w = await real("127.0.0.1", port)
        w.close()
        task.cancel()
        up.close()
    asyncio.run(play())

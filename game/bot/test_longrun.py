"""Durée : journaux archivés sans perte, bilan quotidien, serveur du jeu, plantages en série (run_bot.sh)."""
import gzip
import http.server
import json
import os
import subprocess
import threading
import time

import longrun

HERE = os.path.dirname(os.path.abspath(__file__))


def everything(d, name):
    out = b""
    for p in sorted((d / "archives").glob(name + "-*.gz")) if (d / "archives").exists() else []:
        out += gzip.open(p).read()
    return out + (d / name).read_bytes()


def test_raccourcir_ne_perd_aucune_ligne(tmp_path):
    p = tmp_path / "gain_hist.jsonl"
    want = b"".join(b'{"t": %d}\n' % i for i in range(5000))
    p.write_bytes(want)
    assert not longrun.trim(str(p), 10_000_000, 100)
    assert longrun.trim(str(p), 1000, 100) and p.read_bytes().count(b"\n") == 100
    assert everything(tmp_path, "gain_hist.jsonl") == want and not list(tmp_path.glob("**/*.tmp"))


def test_rotation_archive_au_lieu_d_effacer(tmp_path, monkeypatch):
    src = open(os.path.join(HERE, "bot.py"), encoding="utf-8").read()
    ns = {"os": os, "longrun": longrun}
    exec(src[src.index("def _rotate("):src.index("def now_iso(")], ns)
    p, want = tmp_path / "events.log", b""
    for i in range(2000):
        ns["_rotate"](str(p), max_bytes=500, keep=3)
        line = b'{"n": %d}\n' % i
        want += line
        with open(p, "ab") as f:
            f.write(line)
        if (tmp_path / "events.log.3").exists():
            os.utime(tmp_path / "events.log.3", (1e9 + i, 1e9 + i))      # une date par fichier, comme en vrai
    got = b"".join(gzip.open(x).read() for x in sorted((tmp_path / "archives").glob("events.log-*.gz")))
    got += b"".join((tmp_path / f"events.log.{k}").read_bytes() for k in (3, 2, 1)) + p.read_bytes()
    assert sorted(got.splitlines()) == sorted(want.splitlines())


def test_bilan_une_fois_par_jour(tmp_path):
    ev, mark = [], tmp_path / "fait"
    R = longrun.Report(str(tmp_path), lambda k, **k2: ev.append((k, k2)), lambda m: None, cmd=["sh", "-c", f"echo x >> {mark}"])
    day = time.mktime((2027, 1, 10, 0, 0, 0, 0, 0, -1))
    for m in range(0, 3 * 1440, 10):
        if m == 1440 + 600:                                  # redémarrage du bot en pleine journée : pas de second bilan
            R = longrun.Report(str(tmp_path), lambda k, **k2: ev.append((k, k2)), lambda m: None, cmd=R.cmd)
        R.daily(day + m * 60)
        if R.p:
            R.p.wait()
        if m == 290:
            assert not mark.exists()                         # rien avant 5 h
    assert mark.read_text().count("x") == 3 and ev == [("BILAN", {"ok": True})] * 3


def test_bilan_rate_trois_fois_puis_reessaye_plus_tard(tmp_path):
    ev = []
    R = longrun.Report(str(tmp_path), lambda k, **k2: ev.append((k, k2)), lambda m: None, cmd=["false"])
    t, res = 1000.0, []
    for _ in range(40):
        t += 30
        res.append(R.run(t))
        if R.p:
            R.p.wait()
        if res[-1] is not None:
            break
    assert res[-1] is False and ev == [("BILAN", {"ok": False})] and (tmp_path / "bilan.log").read_text().count("raté") == 3
    R.cmd = ["/introuvable"]
    assert R.run(t + 100) is None                            # générateur absent : une erreur écrite, pas de plantage


def test_serveur_du_jeu_joignable_ou_non():
    code = [200]

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(code[0])
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/"
    try:
        assert longrun.server_up(url)
        code[0] = 403
        assert longrun.server_up(url)
        code[0] = 502
        assert not longrun.server_up(url)
    finally:
        srv.shutdown()
        srv.server_close()
    assert not longrun.server_up(url, timeout=2)


def test_cinq_plantages_de_suite_puis_attente_d_alix(tmp_path):
    b, n, env = tmp_path / "bridge", tmp_path / "n", tmp_path / "env.sh"
    b.mkdir()
    env.write_text(f"python3() {{ echo x >> {n}; return 1; }}\nxdotool() {{ :; }}\nsleep() {{ command sleep 0.02; }}\n")     # /tmp sans droit d'exécution
    sh = tmp_path / "run_bot.sh"
    sh.write_text(open(os.path.join(HERE, "run_bot.sh"), encoding="utf-8").read().replace("/tmp/bot_", str(tmp_path) + "/bot_"))
    p = subprocess.Popen(["bash", str(sh)], env={"PATH": "/usr/bin:/bin", "BRIDGE_DIR": str(b), "BASH_ENV": str(env)}, start_new_session=True)
    try:
        flag = b / "control" / "relances_epuisees"

        def wait(ok):
            for _ in range(500):
                if ok():
                    return True
                time.sleep(0.02)
            return False
        assert wait(flag.exists)
        time.sleep(0.3)
        assert n.read_text().count("x") == 5                 # plus aucun essai
        msg = [json.loads(x.read_text()) for x in (b / "outbox").iterdir()]
        assert len(msg) == 1 and "reprends le minage" in msg[0]["text"]
        json.loads(flag.read_text())
        flag.unlink()                                        # accord d'Alix : les essais reprennent, cinq de plus au maximum
        assert wait(flag.exists)
        assert n.read_text().count("x") == 10
        assert '"RELAUNCH_LIMIT"' in (b / "events.log").read_text()
    finally:
        os.killpg(p.pid, 9)
        p.wait()

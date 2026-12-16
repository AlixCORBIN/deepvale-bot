"""Ajoute une ligne horodatée au journal de SUIVI.md : python3 tools/suivi.py "texte"."""
import os, sys, time
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "SUIVI.md")
s = open(p, encoding="utf-8").read()
line = f"- {time.strftime('%Y-%m-%d %H:%M')} {' '.join(sys.argv[1:])}\n"
mark = "\n## À valider par Alix"
s = s.replace(mark, line + mark, 1) if mark in s else s + line
open(p, "w", encoding="utf-8").write(s)

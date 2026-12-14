"""Lê docs/POLITICA_DE_PRIVACIDADE.md (fonte única) e converte o Markdown simples em HTML."""
import os, re, hashlib
from markupsafe import Markup, escape
ARQ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "POLITICA_DE_PRIVACIDADE.md")

def carregar():
    with open(ARQ, encoding="utf-8") as f: t = f.read().replace("\r\n", "\n")
    versao = re.search(r"^Versão: (\S+)", t, re.M).group(1)
    html, lista = [], False
    for l in t.split("\n"):
        x = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", str(escape(l.strip())))
        item = x.startswith("- ")
        if item != lista: html.append("<ul>" if item else "</ul>"); lista = item
        h = re.match(r"(#{1,3}) (.*)", x)
        if item: html.append(f"<li>{x[2:]}</li>")
        elif h: html.append(f"<h{len(h[1])}>{h[2]}</h{len(h[1])}>")
        elif x: html.append(f"<p>{x}</p>")
    if lista: html.append("</ul>")
    return versao, hashlib.sha256(t.encode()).hexdigest(), Markup("".join(html))

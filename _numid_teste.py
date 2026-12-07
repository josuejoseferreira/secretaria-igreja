"""Atalho SÓ PARA TESTES (nunca importado pelo sistema).
Desde a Fase 1 (identificação da igreja) o número de identificação é obrigatório em todo cadastro NOVO. Os testes antigos
criam membros sem número e não têm a ver com essa regra; este módulo acrescenta um número único e válido (T900001, T900002...)
às criações de cadastro novo (POST /api/membros e aprovação de ficha) que não informam o campo, para que continuem testando
o que já testavam. A regra nova é testada de verdade, sem este atalho, em test_identificacao.py (que NÃO o importa).
Atualizações (PUT) não recebem número: cadastro antigo sem número continua válido (regularização gradual)."""
import itertools, re
from flask.testing import FlaskClient

_seq = itertools.count(900001)
_alvo = re.compile(r"^/api/(membros|portal/fichas/\d+/aprovar)$")
_open = FlaskClient.open

def _open_com_numero(self, *a, **k):
    path = a[0] if a and isinstance(a[0], str) else k.get("path", "")
    j = k.get("json")
    if (str(k.get("method", "GET")).upper() == "POST" and isinstance(path, str) and _alvo.match(path.split("?")[0])
            and isinstance(j, dict) and "nome" in j and "numero_identificacao" not in j):
        k["json"] = {**j, "numero_identificacao": f"T{next(_seq)}"}
    return _open(self, *a, **k)

FlaskClient.open = _open_com_numero

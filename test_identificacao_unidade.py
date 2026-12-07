"""Testes SEM banco de dados da lógica de decisão do número de identificação (permissões, obrigatoriedade, duplicidade, sequência).
Usa uma conexão falsa em memória: não precisa de PostgreSQL. A concorrência real e o índice único são testados em test_identificacao.py."""
import os, sys
os.environ.update(DATABASE_URL="postgresql://x:x@localhost/x", SECRET_KEY="chave-de-teste", ADMIN_PASSWORD="senha-de-teste-123", DEV_SEM_LOGIN="0")
import app as A

res = []
def t(nome, cond): res.append(bool(cond)); print(("OK   " if cond else "FALHA"), nome)

class Cur:
    def __init__(s, row=None): s.row = row
    def fetchone(s): return s.row
class FakeConn:
    """Só entende as consultas de resolver_numid/proximo_numid/audit."""
    def __init__(s, membros): s.membros, s.audit, s.locks = membros, [], 0   # membros: lista de dicts (id, nome, numero_identificacao)
    def execute(s, sql, p=()):
        q = " ".join(sql.split())
        if "pg_advisory_xact_lock" in q: s.locks += 1; return Cur()
        if "numero_identificacao ~ '^[0-9]+$'" in q:
            nums = [m["numero_identificacao"] for m in s.membros if m["numero_identificacao"] and m["numero_identificacao"].isdigit()]
            nums.sort(key=lambda x: (int(x), len(x)), reverse=True); return Cur({"n": nums[0]} if nums else None)
        if "upper(numero_identificacao)=upper" in q:
            for m in s.membros:
                if m["numero_identificacao"] and m["numero_identificacao"].upper() == p[0].upper() and m["id"] != p[1]: return Cur(m)
            return Cur()
        if q.startswith("INSERT INTO auditoria"): s.audit.append(p); return Cur()
        raise AssertionError("consulta inesperada: " + q)

def M(i, n, nome="X"): return dict(id=i, nome=nome, numero_identificacao=n)
def rodar(admin, d, atual, novo, membros=None):
    c = FakeConn(membros if membros is not None else [])
    with A.app.test_request_context("/"):
        A.g.admin = admin; A.g.perfil = "admin" if admin else "usuario"
        out = A.resolver_numid(c, d, atual, novo)
    r = out[2]; status = r[1] if r else None
    return out[0], out[1], status, c
def op(c): return [a[4] for a in c.audit]

# normalização / formato
t("normaliza: tira só espaços das pontas e mantém zeros", A.normalizar_numid("  0121 ") == ("0121", None))
t("normaliza: vazio e None viram None sem erro", A.normalizar_numid("") == (None, None) and A.normalizar_numid(None) == (None, None))
t("normaliza: aceita alfanumérico, barra, hífen e ponto", all(A.normalizar_numid(x)[1] is None for x in ("A-12/B", "12.3", "0001", "x9")))
t("normaliza: recusa espaço no meio, símbolo e mais de 20 caracteres", all(A.normalizar_numid(x)[1] for x in ("1 2", "12#", "1" * 21, "-1", 12)))
t("sequência: 0120->0121, 0009->0010, 9999->10000, sem número->None", [A.calcular_proximo_numid(x) for x in ("0120", "0009", "9999", None)] == ["0121", "0010", "10000", None])
t("sequência considera o maior numérico (inclusive manual) e ignora alfanumérico", A.proximo_numid(FakeConn([M(1, "0120"), M(2, "A-12"), M(3, "0125"), M(4, None)])) == "0126")
t("sequência: '121' e '0121' empatam em valor; mantém a largura do mais largo", A.proximo_numid(FakeConn([M(1, "121"), M(2, "0121")])) == "0122")
t("sequência: sem nenhum número numérico não inventa (None)", A.proximo_numid(FakeConn([M(1, "A-1"), M(2, None)])) is None)

# administrador
v, modo, st, c = rodar(True, dict(numero_identificacao="0121"), None, True, [M(1, "0120")])
t("admin, novo, manual válido: grava '0121' e usa o bloqueio de aviso", (v, modo, st) == ("0121", "manual", None) and c.locks == 1)
v, modo, st, c = rodar(True, dict(), None, True); t("admin, novo, campo ausente: obrigatório (400)", v is None and st == 400)
v, modo, st, c = rodar(True, dict(numero_identificacao=""), None, True); t("admin, novo, vazio: obrigatório (400)", v is None and st == 400)
v, modo, st, c = rodar(True, dict(numero_auto=True), None, True, [M(1, "0120"), M(2, "0125")])
t("admin, novo, automático: próximo = 0126 e usa o bloqueio", (v, modo, st) == ("0126", "automatica", None) and c.locks == 1)
v, modo, st, c = rodar(True, dict(numero_auto=True, numero_identificacao="9999"), None, True, [M(1, "0120")]); t("admin, automático ignora o texto digitado", v == "0121")
v, modo, st, c = rodar(True, dict(numero_auto=True), None, True, [M(1, "A-1")]); t("admin, automático sem sequência numérica: 409, não inventa número", v is None and st == 409)
v, modo, st, c = rodar(True, dict(numero_auto=True), M(5, "0007"), False, [M(5, "0007")]); t("admin, membro com número + automático: 400 (nunca renumera sozinho)", v is None and st == 400)
v, modo, st, c = rodar(True, dict(numero_identificacao="0120"), None, True, [M(1, "0120", "Fulano")]); t("admin, duplicado: 409 citando o outro cadastro", v is None and st == 409)
v, modo, st, c = rodar(True, dict(numero_identificacao="a-12"), None, True, [M(1, "A-12")]); t("admin, duplicado sem diferenciar maiúsculas: 409", st == 409)
v, modo, st, c = rodar(True, dict(numero_identificacao="0007"), M(5, "0007"), False, [M(5, "0007")]); t("admin, mesmo número do próprio cadastro: sem mudança", (v, st) == (None, None))
v, modo, st, c = rodar(True, dict(numero_identificacao="0008"), M(5, "0007"), False, [M(5, "0007")]); t("admin, edição para número livre: grava '0008'", (v, modo, st) == ("0008", "manual", None))
v, modo, st, c = rodar(True, dict(numero_identificacao="0008"), M(5, "0007"), False, [M(5, "0007"), M(6, "0008")]); t("admin, edição para número de outro: 409", v is None and st == 409)
v, modo, st, c = rodar(True, dict(numero_identificacao=""), M(5, "0007"), False, [M(5, "0007")]); t("admin, apagar número já atribuído: 400", v is None and st == 400)
v, modo, st, c = rodar(True, dict(nome="x"), M(5, "0007"), False, [M(5, "0007")]); t("admin, edição sem o campo: não mexe (campo ausente)", (v, st) == (None, None))
v, modo, st, c = rodar(True, dict(numero_identificacao=""), M(5, None), False, [M(5, None)]); t("admin, cadastro antigo sem número e campo vazio: segue sem bloquear (regularização gradual)", (v, st) == (None, None))
v, modo, st, c = rodar(True, dict(numero_identificacao="12 3"), None, True); t("admin, formato inválido: 400", v is None and st == 400)

# usuário comum
v, modo, st, c = rodar(False, dict(numero_identificacao="0121"), None, True)
t("comum, cadastro novo: 403 e fica na auditoria como negado", v is None and st == 403 and op(c) == ["membro_identificacao_negada"] and c.audit[0][-1] == "negado")
v, modo, st, c = rodar(False, dict(numero_identificacao="0008"), M(5, "0007"), False); t("comum, tenta alterar: 403 e auditoria de negado", v is None and st == 403 and op(c) == ["membro_identificacao_negada"])
v, modo, st, c = rodar(False, dict(numero_auto=True), M(5, None), False); t("comum, tenta gerar automático: 403", st == 403)
v, modo, st, c = rodar(False, dict(numero_identificacao=""), M(5, "0007"), False); t("comum, tenta apagar: 403", st == 403)
v, modo, st, c = rodar(False, dict(numero_identificacao="0007"), M(5, "0007"), False); t("comum, reenvia o mesmo número (formulário): ok, nada muda, sem auditoria", (v, st) == (None, None) and not c.audit and c.locks == 0)
v, modo, st, c = rodar(False, dict(nome="x"), M(5, "0007"), False); t("comum, edita sem o campo: ok e o número fica", (v, st) == (None, None))
v, modo, st, c = rodar(False, dict(numero_identificacao=""), M(5, None), False); t("comum, cadastro antigo sem número, campo vazio: ok", (v, st) == (None, None))

print(f"\nAprovados: {sum(res)} | Reprovados: {len(res)-sum(res)}"); sys.exit(0 if all(res) else 1)

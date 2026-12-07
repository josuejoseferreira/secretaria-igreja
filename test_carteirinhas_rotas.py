"""Testes SEM banco das rotas de geração/histórico/download de carteirinhas, com uma conexão falsa em memória.
Verifica a lógica em Python (validação, tudo-ou-nada, tipo da emissão, nome do arquivo, PDF gerado, auditoria, permissão).
NÃO valida o SQL: isso é feito por test_carteirinhas.py, com PostgreSQL de verdade."""
import os, re, sys, datetime
os.environ.update(DATABASE_URL="postgresql://x:x@localhost/x", SECRET_KEY="chave-de-teste", ADMIN_PASSWORD="senha-de-teste-123", DEV_SEM_LOGIN="0")
import app as A

res = []
def t(nome, cond): res.append(bool(cond)); print(("OK   " if cond else "FALHA"), nome)
def paginas(pdf): return len(re.findall(rb"/Type /Page\b", pdf))

class Cur:
    def __init__(s, rows=None): s.rows = rows or []
    def fetchone(s): return s.rows[0] if s.rows else None
    def fetchall(s): return list(s.rows)
class Banco:
    def __init__(s):
        s.membros = {}; s.fotos = {}; s.arquivos = []; s.emissoes = []; s.audit = []; s.locks = 0; s.commits = 0
    def add(s, i, nome, num, status="Ativo", memb="Membro", cargo="Membro", cong="Central", excl=None, tem=False):
        s.membros[i] = dict(id=i, nome=nome, numero_identificacao=num, status=status, status_membresia=memb, excluido_em=excl, congregacao=cong, cargo=cargo, tem=tem)
    def __enter__(s): return s
    def __exit__(s, et, ev, tb):
        if et is None: s.commits += 1
        return False
    def execute(s, sql, p=()):
        q = " ".join(sql.split())
        if "pg_advisory_xact_lock" in q: s.locks += 1; return Cur()
        if q.startswith("SELECT m.id,m.nome,m.numero_identificacao,m.status"):
            tem = {e["membro_id"] for e in s.emissoes}
            return Cur([dict(m, tem=m["id"] in tem) for i, m in sorted(s.membros.items(), key=lambda kv: kv[1]["nome"]) if i in p[0]])
        if "to_char(now()" in q: return Cur([dict(y="2026")])
        if "max(substring(nome_arquivo" in q:
            ns = [int(re.search(r"_(\d+)\.pdf$", a["nome_arquivo"]).group(1)) for a in s.arquivos]; return Cur([dict(n=max(ns, default=0) + 1)])
        if "FROM membro_foto" in q: return Cur([dict(imagem=s.fotos[p[0]])] if p[0] in s.fotos else [])
        if q.startswith("INSERT INTO carteirinha_arquivos"):
            a = dict(zip(("nome_arquivo", "pdf", "tamanho", "quantidade", "paginas", "tipo", "usuario_id", "usuario_nome"), p), id=len(s.arquivos) + 1, criado_em=datetime.datetime(2026, 12, 6, 18, 0, tzinfo=datetime.timezone.utc))
            s.arquivos.append(a); return Cur([dict(id=a["id"], criado_em=a["criado_em"])])
        if q.startswith("INSERT INTO carteirinha_emissoes"): s.emissoes.append(dict(zip(("arquivo_id", "membro_id", "tipo", "numero_identificacao"), p))); return Cur()
        if q.startswith("INSERT INTO auditoria"): s.audit.append(p); return Cur()
        if q.startswith("SELECT id,nome_arquivo,criado_em"):   # só os metadados, como o SQL real (sem os bytes do PDF)
            return Cur([{k: a[k] for k in ("id", "nome_arquivo", "criado_em", "quantidade", "paginas", "tipo", "usuario_nome")} for a in sorted(s.arquivos, key=lambda a: -a["id"])])
        if q.startswith("SELECT nome_arquivo,pdf,quantidade"): return Cur([a for a in s.arquivos if a["id"] == p[0]])
        raise AssertionError("consulta inesperada: " + q[:120])

def chamar(fn, banco, admin=True, json=None, **kw):
    A.conn = lambda *a, **k: banco
    with A.app.test_request_context("/", method="POST", json=json):
        A.g.admin = admin; A.g.perfil = "admin" if admin else "usuario"; A.session["uid"] = 1; A.session["nome"] = "Administrador"
        r = fn(**kw)
    resp, status = (r if isinstance(r, tuple) else (r, r.status_code))
    return status, (resp.get_json(silent=True) if resp.is_json else resp)

b = Banco()
b.add(1, "João da Silva", "0121"); b.add(2, "Maria Oliveira", "0122", tem=True); b.add(3, "Paulo Santos", "0123", cargo="Pastor", cong="Norte")
b.add(4, "Sem Número", None); b.add(5, "Inativo", "0130", status="Inativo"); b.add(6, "Congregado", "0131", memb="Congregado"); b.add(7, "Excluído", "0132", excl="2026-01-01")
b.emissoes.append(dict(arquivo_id=0, membro_id=2, tipo="emissao", numero_identificacao="0122"))

s, j = chamar(A.cart_gerar, b, json={"ids": [1]})
a = j["arquivo"]
t("individual: 201, 1 membro, 2 páginas, emissao, nome 001", s == 201 and (a["quantidade"], a["paginas"], a["tipo"], a["nome_arquivo"]) == (1, 2, "emissao", "Carteirinhas_2026_001.pdf"))
pdf = b.arquivos[0]["pdf"]
t("o PDF gravado tem 2 páginas e o tamanho registrado confere", paginas(pdf) == 2 and b.arquivos[0]["tamanho"] == len(pdf) and pdf[:5] == b"%PDF-")
t("grava a emissão com o número impresso e o responsável no arquivo", b.emissoes[-1] == dict(arquivo_id=1, membro_id=1, tipo="emissao", numero_identificacao="0121") and b.arquivos[0]["usuario_nome"] == "Administrador" and b.arquivos[0]["usuario_id"] == 1)
t("auditoria: carteirinhas_geradas com arquivo, quantidade, tipo e membros", b.audit and b.audit[-1][4] == "carteirinhas_geradas" and b.audit[-1][7] is None and b.audit[-1][8].obj["membros"] == [1] and b.audit[-1][8].obj["arquivo"] == "Carteirinhas_2026_001.pdf")
t("usa o bloqueio (gerações simultâneas não repetem nome) e confirma a transação", b.locks == 1 and b.commits == 1)

s, j = chamar(A.cart_gerar, b, json={"ids": [3, 1, 3, 1]})
t("lote: ids repetidos contam uma vez; nome sequencial 002; 4 páginas", s == 201 and j["arquivo"]["quantidade"] == 2 and j["arquivo"]["nome_arquivo"].endswith("_002.pdf") and paginas(b.arquivos[1]["pdf"]) == 4)
t("lote com Paulo (1ª emissão) e João (já tinha cartão) é 'mista', cada um com o seu tipo", j["arquivo"]["tipo"] == "mista" and {e["membro_id"]: e["tipo"] for e in b.emissoes if e["arquivo_id"] == 2} == {3: "emissao", 1: "segunda_via"})
s, j = chamar(A.cart_gerar, b, json={"ids": [1, 2, 3]})
t("lote só com quem já tem cartão é 'segunda_via'", s == 201 and j["arquivo"]["tipo"] == "segunda_via" and {e["tipo"] for e in b.emissoes if e["arquivo_id"] == j["arquivo"]["id"]} == {"segunda_via"})
b.add(8, "Novo", "0140"); s, j = chamar(A.cart_gerar, b, json={"ids": [8, 1]})
t("lote com 1ª emissão + segunda via vira 'mista'", s == 201 and j["arquivo"]["tipo"] == "mista" and sorted(e["tipo"] for e in b.emissoes if e["arquivo_id"] == j["arquivo"]["id"]) == ["emissao", "segunda_via"])

n_arq, n_em, n_aud = len(b.arquivos), len(b.emissoes), len(b.audit)
for rotulo, ids, trecho in (("sem número", [1, 4], "Sem Número: sem número de identificação"), ("inativo", [5], "Inativo: membro não está ativo"), ("congregado", [6], "Congregado: membro não está ativo"), ("excluído", [7], "Excluído: membro não está ativo"), ("inexistente", [1, 999], "não existem mais")):
    s, j = chamar(A.cart_gerar, b, json={"ids": ids})
    t(f"recusa ({rotulo}): 400, mensagem clara e 'Nenhuma carteirinha foi gerada'", s == 400 and trecho in j["erro"] and "Nenhuma carteirinha foi gerada" in j["erro"])
t("tudo ou nada: as recusas não gravaram arquivo, emissão nem auditoria", (len(b.arquivos), len(b.emissoes), len(b.audit)) == (n_arq, n_em, n_aud))
t("seleção inválida: 400", all(chamar(A.cart_gerar, b, json=x)[0] == 400 for x in ({"ids": []}, {}, {"ids": "1"}, {"ids": [True]}, {"ids": ["1"]}, {"ids": [1.5]}, None)))
s, j = chamar(A.cart_gerar, b, json={"ids": list(range(1, A.CART_MAX_LOTE + 2))}); t("limite por arquivo", s == 400 and "no máximo" in j["erro"])
t("usuário comum: 403 em todas as rotas de geração e histórico", all(chamar(fn, b, admin=False, json={"ids": [1]}, **kw)[0] == 403 for fn, kw in ((A.cart_gerar, {}), (A.cart_arquivos, {}), (A.cart_baixar, {"id": 1}), (A.cart_resumo, {}), (A.cart_lista, {}), (A.cart_ids, {}))) and (len(b.arquivos), len(b.emissoes)) == (n_arq, n_em))

# foto do cadastro entra no cartão; foto estragada não derruba o lote
from PIL import Image; import io
im = Image.new("RGB", (600, 800), (20, 80, 200)); bf = io.BytesIO(); im.save(bf, "JPEG"); b.fotos[8] = bf.getvalue(); b.fotos[1] = b"lixo"
s, j = chamar(A.cart_gerar, b, json={"ids": [8]}); pdf8 = b.arquivos[-1]["pdf"]
t("com foto no cadastro, o PDF leva a imagem", s == 201 and b"/Subtype /Image" in pdf8)
s, j = chamar(A.cart_gerar, b, json={"ids": [1]}); t("foto ilegível não derruba a geração (sai com a moldura FOTO)", s == 201 and b"/Subtype /Image" not in b.arquivos[-1]["pdf"])

# histórico e download
s, j = chamar(A.cart_arquivos, b)
t("histórico: lista do mais novo para o mais antigo, com data, quantidade e responsável", s == 200 and [x["id"] for x in j] == sorted((x["id"] for x in j), reverse=True) and j[0]["usuario_nome"] == "Administrador")
s, r = chamar(A.cart_baixar, b, id=1)
t("download: PDF como anexo, com o nome do arquivo, sem cache, exatamente os bytes gravados", s == 200 and r.data == b.arquivos[0]["pdf"] and r.mimetype == "application/pdf" and 'filename="Carteirinhas_2026_001.pdf"' in r.headers["Content-Disposition"] and r.headers["Cache-Control"] == "no-store")
t("download fica na auditoria", b.audit[-1][4] == "carteirinha_arquivo_baixado" and b.audit[-1][6] == "1")
t("download de arquivo inexistente: 404", chamar(A.cart_baixar, b, id=999)[0] == 404)

# biblioteca de PDF ausente: mensagem clara em vez de erro 500
import builtins; real = builtins.__import__
def sem_pdf(nome, *a, **k):
    if nome == "carteirinha_pdf": raise ImportError("sem reportlab")
    return real(nome, *a, **k)
sys.modules.pop("carteirinha_pdf", None); builtins.__import__ = sem_pdf
try: s, j = chamar(A.cart_gerar, b, json={"ids": [1]})
finally: builtins.__import__ = real
t("reportlab ausente no servidor: 503 com instrução de instalação, nada gravado", s == 503 and "requirements.txt" in j["erro"])

print(f"\nAprovados: {sum(res)} | Reprovados: {len(res)-sum(res)}"); sys.exit(0 if all(res) else 1)

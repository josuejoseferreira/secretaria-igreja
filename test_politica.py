"""Ciência obrigatória. TEST_DATABASE_URL deve terminar em _test (é zerado)."""
import os, sys
URL = os.environ.get("TEST_DATABASE_URL", "")
if not URL.split("?")[0].endswith("_test"): sys.exit("Defina TEST_DATABASE_URL com um banco terminado em _test.")
SENHA = "Senha-suporte-123"
os.environ.update(DATABASE_URL=URL, DATABASE_URL_DIRECT=URL, SECRET_KEY="chave-de-teste", COOKIE_SECURE="0", SUPORTE_LOGIN="suporte", SUPORTE_PASSWORD=SENHA)
import psycopg
with psycopg.connect(URL, autocommit=True) as k: k.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
import app as A
A.init_db()
res = []
def t(nome, ok): res.append(bool(ok)); print("OK   " if ok else "FALHA", nome)
def q(sql):
    with A.conn() as k: return k.execute(sql).fetchall()
c = A.app.test_client()
def tk():
    with c.session_transaction() as s: return s.get("csrf", "")
def post(rota, **d): return c.post(rota, data=dict(csrf=tk(), **d))
def destino(u): return c.get(u).headers.get("Location")
with A.conn() as k: k.execute("UPDATE usuarios SET trocar_senha=true WHERE login='suporte'")
c.get("/login"); post("/login", login="suporte", senha=SENHA); c.get("/confirmar-politica")
v = A.politica.carregar()[0]
for u in ("/", "/minha-senha"): t("bloqueia " + u, destino(u) == "/confirmar-politica")
t("API bloqueada", c.get("/api/membros").status_code == 403)
post("/minha-senha", atual=SENHA, nova="Nova-senha-456", confirma="Nova-senha-456")
t("não troca a senha sem ciência", q("SELECT trocar_senha FROM usuarios")[0]["trocar_senha"])
t("sem marcar não libera", post("/confirmar-politica", versao=v).status_code == 400 and not q("SELECT 1 FROM aceite_politica"))
post("/confirmar-politica", ciente="sim", versao=v, usuario_id=999)
r = q("SELECT a.*, u.login FROM aceite_politica a JOIN usuarios u ON u.id=a.usuario_id")
t("registro da conta, versão e data", len(r) == 1 and r[0]["login"] == "suporte" and r[0]["versao"] == v and r[0]["confirmado_em"])
t("segue para a senha", destino("/") == "/minha-senha")
post("/minha-senha", atual=SENHA, nova="Nova-senha-456", confirma="Nova-senha-456")
t("acesso normal", c.get("/").status_code == 200)
antigo = A.politica.carregar; A.politica.carregar = lambda: ("2.0",) + antigo()[1:]
t("nova versão exige ciência", destino("/") == "/confirmar-politica")
post("/confirmar-politica", ciente="sim", versao="2.0")
t("histórico preservado", len(q("SELECT 1 FROM aceite_politica")) == 2)
t("política pública", A.app.test_client().get("/privacidade").status_code == 200)
print(sum(res), "de", len(res)); sys.exit(0 if all(res) else 1)

"""Portal do Membro: liberação por CPF e senha individual. Banco terminado em _test (é apagado e recriado)."""
import os, sys
URL = os.environ.get("TEST_DATABASE_URL", "")
if not URL.split("?")[0].endswith("_test"): sys.exit("Defina TEST_DATABASE_URL com um banco terminado em _test (ele é zerado).")
os.environ.update(DATABASE_URL=URL, DATABASE_URL_DIRECT=URL, SECRET_KEY="chave-de-teste", COOKIE_SECURE="0", SUPORTE_LOGIN="suporte", SUPORTE_PASSWORD="Senha-suporte-123")
import psycopg
with psycopg.connect(URL, autocommit=True) as c: c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
import app as A
A.init_db()
res = []
def t(n, ok): res.append(bool(ok)); print("OK   " if ok else "FALHA", n)
def q(s, p=()):
    with A.conn() as c: return c.execute(s, p).fetchall()
def tok(c):
    with c.session_transaction() as s: return s.get("csrf", "")
def api(c, m, rota, d=None): return getattr(c, m)(rota, json=d, headers={"X-CSRF-Token": tok(c)})
def cpf(n):
    d = [int(x) for x in f"{100000000 + n:09d}"]
    for i in (10, 11): d.append(sum(a * b for a, b in zip(d, range(i, 1, -1))) * 10 % 11 % 10)
    s = "".join(map(str, d)); return f"{s[:3]}.{s[3:6]}.{s[6:9]}-{s[9:]}"

adm = A.app.test_client(); adm.get("/login")
adm.post("/login", data=dict(login="suporte", senha="Senha-suporte-123", csrf=tok(adm)))
adm.get("/confirmar-politica"); adm.post("/confirmar-politica", data=dict(csrf=tok(adm), ciente="sim", versao=A.politica.carregar()[0])); adm.get("/")
api(adm, "post", "/api/congregacoes", dict(nome="Sede Teste", codigo="ST", ativo=True))
cg = q("SELECT id FROM congregacoes WHERE nome='Sede Teste'")[0]["id"]
def ficha(nome, n, **x):
    return dict(dict(nome=nome, data_nascimento="1990-05-10", sexo="Feminino", estado_civil="Solteiro(a)", cpf=cpf(n), cep="25000-000", uf="RJ", logradouro="Rua A",
        numero="1", complemento="Casa", bairro="Centro", cidade="Cachoeiras", congregacao_id=cg, status="Ativo", status_membresia="Membro",
        data_conversao="2005-01-01", data_batismo="2006-01-01", numero_identificacao=str(1000 + n)), **x)
for nome, n in (("Ana Teste", 1), ("Bia Teste", 2)): api(adm, "post", "/api/membros", ficha(nome, n))
oficial = lambda: q("SELECT nome,logradouro,data_batismo,cpf FROM membros ORDER BY id")
antes = oficial(); t("dois cadastros de teste criados", len(antes) == 2)

P = "/api/config/portal-membro"
t("ativa o portal; não devolve senha geral", "codigo" not in api(adm, "put", P, dict(ativo=True)).get_json())
def entrar(n, senha=None, ip="10.0.0.1"):
    c = A.app.test_client(); c.environ_base["REMOTE_ADDR"] = ip; c.get("/membro")
    r = c.post("/membro", data=dict(cpf=cpf(n), senha=senha or "", acao="alterar" if senha is not None else "enviar", csrf=tok(c)))
    if r.status_code == 302: c.get("/portal")
    return c, r.status_code
def envio(c, nome, n, **x): return api(c, "put", "/api/portal/meu-cadastro", ficha(nome, n, **x))

t("CPF não liberado é recusado", entrar(1, ip="10.0.1.1")[1] == 400)
r = api(adm, "post", P + "/liberar", dict(cpf=cpf(1))); lib = r.get_json()["liberacoes"][0]["id"]
t("libera o CPF", r.status_code == 200)
m, s = entrar(1); t("entra só com o CPF, sem senha", s == 302)
d = m.get("/api/portal/meu-cadastro").get_json()
t("envio não mostra dados gravados", d["nome"] is None and d["logradouro"] is None and d["cpf"] == cpf(1))
t("envia sem senha; CPF trocado pelo navegador é ignorado", envio(m, "Ana Teste", 1, cpf=cpf(2), logradouro="Rua Nova", data_batismo="").status_code == 200)
f = q("SELECT * FROM portal_fichas ORDER BY id DESC LIMIT 1")[0]
t("ficha pendente no cadastro certo", f["situacao"] == "pendente" and f["dados"]["cpf"] == cpf(1))
t("opcional em branco não apaga", f["dados"]["data_batismo"] == "2006-01-01")
t("membro não altera o cadastro oficial", oficial() == antes)
for metodo, rota in (("get", "/api/membros"), ("put", "/api/membros/1"), ("post", f"/api/portal/fichas/{f['id']}/aprovar"), ("post", P + "/senha")):
    t(f"membro sem acesso a {metodo} {rota}", api(m, metodo, rota, {} if metodo != "get" else None).status_code in (302, 401, 403))
api(adm, "post", f"{P}/encerrar/{lib}")
t("encerramento derruba a sessão", envio(m, "Ana Teste", 1).status_code == 401)
t("após encerrar não entra", entrar(1, ip="10.0.1.2")[1] == 400)
api(adm, "post", P + "/liberar", dict(cpf=cpf(3))); n3, s = entrar(3)
t("CPF sem cadastro, liberado, envia", s == 302 and envio(n3, "Novo Teste", 3).status_code == 200 and len(oficial()) == 2)

gerar = lambda n: api(adm, "post", P + "/senha", dict(cpf=cpf(n))).get_json()["senha"]
s1, s2 = gerar(1), gerar(2)
h = q("SELECT senha_hash FROM portal_senhas ORDER BY membro_id")
t("senhas distintas e gravadas só como hash", s1 != s2 and s1 not in h[0]["senha_hash"] and A.check_password_hash(h[0]["senha_hash"], s1))
t("senha de outro membro é recusada", entrar(1, s2, "10.0.2.1")[1] == 400 and entrar(2, s1, "10.0.2.2")[1] == 400)
a1, s = entrar(1, s1); t("senha própria entra (sem liberação)", s == 302)
t("vê somente o próprio cadastro", a1.get("/api/portal/meu-cadastro").get_json()["nome"] == "Ana Teste")
t("pede correção com senha", envio(a1, "Ana Corrigida", 1).status_code == 200 and oficial() == antes)
novo_s1 = gerar(1)
t("redefinir derruba a sessão e a senha antiga", a1.get("/api/portal/meu-cadastro").status_code == 401 and entrar(1, s1, "10.0.2.3")[1] == 400 and entrar(1, novo_s1)[1] == 302)
api(adm, "post", P + "/senha/revogar", dict(cpf=cpf(1)))
t("senha revogada não entra", entrar(1, novo_s1, "10.0.2.4")[1] == 400)
for i in range(5): entrar(2, "errada123", f"10.0.3.{i}")
t("5 erros bloqueiam a senha, mesmo trocando de origem", entrar(2, s2, "10.0.3.9")[1] == 400)
t("redefinir desbloqueia", entrar(2, gerar(2), "10.0.3.10")[1] == 302)
for i in range(5): entrar(9, ip="10.0.4.1")
t("limite por origem (429)", entrar(9, ip="10.0.4.1")[1] == 429)

f = q("SELECT id,membro_id,dados FROM portal_fichas WHERE membro_id IS NOT NULL AND situacao='pendente'")[0]
r = api(adm, "post", f"/api/portal/fichas/{f['id']}/recusar", dict(justificativa="Dados não conferem"))
t("Secretaria recusa; cadastro intacto", r.status_code == 200 and oficial() == antes)
a1b = gerar(1); c1, _ = entrar(1, a1b, "10.0.5.1"); envio(c1, "Ana Aprovada", 1)
fid = q("SELECT id FROM portal_fichas WHERE membro_id IS NOT NULL AND situacao='pendente'")[0]["id"]
r = api(adm, "post", f"/api/portal/fichas/{fid}/aprovar", ficha("Ana Aprovada", 1))
t("Secretaria aprova pelo formulário", r.status_code == 200 and oficial()[0]["nome"] == "Ana Aprovada")
ops = {x["operacao"] for x in q("SELECT operacao FROM auditoria")}
t("auditoria registra as operações", {"portal_cpf_liberado", "portal_cpf_encerrado", "portal_senha_individual_gerada", "portal_senha_individual_redefinida", "portal_senha_individual_revogada", "portal_senha_individual_bloqueada", "portal_entrada_falha"} <= ops)
api(adm, "put", P, dict(ativo=False))
t("chave geral desligada bloqueia tudo", c1.get("/api/portal/meu-cadastro").status_code == 401)
t("telas principais seguem respondendo", all(adm.get(u).status_code == 200 for u in ("/", "/api/membros", "/api/congregacoes", "/api/portal/fichas", P)))
print(f"{sum(res)}/{len(res)}"); sys.exit(0 if all(res) else 1)

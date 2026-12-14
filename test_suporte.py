"""Contas e autenticação, contra PostgreSQL real (nome do banco termina em _test; é apagado e recriado).
    TEST_DATABASE_URL=postgresql://postgres:SENHA@localhost:5432/secretaria_test python test_suporte.py"""
import os, sys, io, re, subprocess, contextlib

BASE = os.path.dirname(os.path.abspath(__file__))
URL = os.environ.get("TEST_DATABASE_URL", "")
if not URL.split("?")[0].endswith("_test"): sys.exit("Defina TEST_DATABASE_URL com um banco terminado em _test (ele é zerado).")
SENHA_SUP = "Senha-suporte-123"
ENV = dict(DATABASE_URL=URL, DATABASE_URL_DIRECT=URL, SECRET_KEY="chave-de-teste", HOST="127.0.0.1", COOKIE_SECURE="0",
           SUPORTE_LOGIN="suporte", SUPORTE_PASSWORD=SENHA_SUP)
os.environ.update(ENV)
import psycopg
import app as A

res = []
def t(nome, ok, extra=""):
    res.append(bool(ok)); print("OK   " if ok else "FALHA", nome, "" if ok else extra)
def zerar():
    with psycopg.connect(URL, autocommit=True) as c: c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
def q(sql, p=()):
    with A.conn() as c: return c.execute(sql, p).fetchall()
def contas(): return q("SELECT * FROM usuarios ORDER BY id")
def logins(): return [u["login"] for u in contas()]
def cli(*args, **env):
    """Executa o app.py como no servidor, em outro processo."""
    return subprocess.run([sys.executable, "app.py", *args], cwd=BASE, env=dict(os.environ, **env), capture_output=True, text=True)
def token(c):
    with c.session_transaction() as s: return s.get("csrf", "")
def entrar(login, senha, ip="10.0.0.1"):
    c = A.app.test_client(); c.environ_base["REMOTE_ADDR"] = ip; c.get("/login")
    r = c.post("/login", data=dict(login=login, senha=senha, csrf=token(c)))
    if r.status_code == 302: c.get("/", follow_redirects=True)   # o login renova a sessão; a tela inicial gera o novo token CSRF
    if r.status_code == 302 and c.get("/confirmar-politica").status_code == 200:
        c.post("/confirmar-politica", data=dict(csrf=token(c), ciente="sim", versao=A.politica.carregar()[0])); c.get("/", follow_redirects=True)
    return c, r.status_code == 302
def api(c, metodo, rota, **d):
    return getattr(c, metodo)(rota, json=d or None, headers={"X-CSRF-Token": token(c)})
def novo(c, login, perfil="admin", nome="Pessoa da Igreja", senha="Senha-123456", congs=()):
    return api(c, "post", "/api/usuarios", nome=nome, login=login, senha=senha, perfil=perfil, ativo=True, congregacoes=list(congs))
def trocar(c, atual, nova, conf=None):
    return c.post("/minha-senha", data=dict(atual=atual, nova=nova, confirma=conf or nova, csrf=token(c)))
def sql_recusado(sql, p=()):
    try:
        with A.conn() as c: c.execute(sql, p)
    except psycopg.Error: return True
    return False

print("== Variáveis ==")
zerar()
for v in ("", "admin", "outro"):
    r = cli("migrate", SUPORTE_LOGIN=v); t(f"não instala com SUPORTE_LOGIN={v!r}", r.returncode != 0 and "SUPORTE_LOGIN" in r.stderr)
for v in ("", "abcd1234", "somenteletras", "123456789"):
    r = cli("migrate", SUPORTE_PASSWORD=v)
    t(f"não instala com SUPORTE_PASSWORD={v!r}", r.returncode != 0 and "SUPORTE_PASSWORD" in r.stderr, r.stderr[-200:])
t("instalação que falha não deixa nada no banco", q("SELECT to_regclass('usuarios') t")[0]["t"] is None)

t("regra do suporte: 8 não, 9 sim; sem letras ou sem números não",
  [A.erro_senha(x, "suporte") is None for x in ("abcd1234", "abcde1234", "abcdefghi", "123456789", "abcde1234567890")] == [False, True, False, False, True])
r = cli("migrate", SUPORTE_PASSWORD="abcde1234"); t("instala com senha de 9 caracteres", r.returncode == 0, r.stderr[-300:])
t("autentica com as credenciais configuradas (também 'Suporte')", entrar("suporte", "abcde1234", "10.1.0.1")[1] and entrar("Suporte", "abcde1234", "10.1.0.2")[1])
t("rejeita senha e login errados", not entrar("suporte", "abcde1235", "10.1.0.3")[1] and not entrar("admin", "abcde1234", "10.1.0.4")[1])
t("check aceita a instalação completa", cli("check").returncode == 0)
h = contas()[0]["senha_hash"]
r = cli("diagnosticar-suporte", SUPORTE_PASSWORD="abcde1234"); t("diagnóstico: senha confere", r.returncode == 0 and "abcde1234" not in r.stdout, r.stdout + r.stderr)
r = cli("diagnosticar-suporte", SUPORTE_PASSWORD="outra-1234"); t("diagnóstico: senha diferente é apontada", r.returncode == 1 and "NÃO confere" in r.stdout)
cli("migrate", SUPORTE_PASSWORD="outra-1234"); t("conta e senha existentes são preservadas", len(contas()) == 1 and contas()[0]["senha_hash"] == h)
with psycopg.connect(URL, autocommit=True) as c: c.execute("TRUNCATE usuarios CASCADE")
r = cli("check"); t("check falha claramente sem a conta de suporte", r.returncode != 0 and "não existe" in r.stderr, r.stderr)
for v in ("DATABASE_URL", "SECRET_KEY", "SUPORTE_LOGIN"):
    r = cli("check", **{v: ""}); t(f"sem {v}: erro claro", r.returncode != 0 and v in r.stderr, r.stderr[-200:])
zerar()

print("== Instalação nova ==")
r = cli("migrate"); t("python app.py migrate conclui", r.returncode == 0, r.stderr[-400:])
u = contas()
t("existe exatamente uma conta: suporte / Suporte técnico / Administrador ativo",
  [(x["login"], x["nome"], x["perfil"], x["ativo"]) for x in u] == [("suporte", "Suporte técnico", "admin", True)], u)
t("sem contas admin, zack, encerrada-* ou inativas",
  not q("SELECT 1 FROM usuarios WHERE lower(login) IN ('admin','zack') OR login LIKE 'encerrada-%%' OR NOT ativo"))
t("senha gravada apenas como hash", u[0]["senha_hash"].startswith("$argon2") and SENHA_SUP not in u[0]["senha_hash"])
t("criação auditada", len(q("SELECT 1 FROM auditoria WHERE operacao='conta_suporte_criada'")) == 1)
r = cli("migrate", SUPORTE_PASSWORD="Outra-senha-456"); t("migrate repetido não duplica nem troca a senha", r.returncode == 0 and contas() == u)
r = cli("check", SUPORTE_PASSWORD=""); t("depois de instalado, o sistema não precisa de SUPORTE_PASSWORD", r.returncode == 0, r.stderr)
for cmd in ("encerrar-conta", "criar-suporte"):
    r = cli(cmd, "x"); t(f"comando '{cmd}' não altera nada", contas() == u)

print("== Primeiro administrador e usuários da igreja ==")
sup, ok = entrar("suporte", SENHA_SUP); t("suporte entra pela tela de login", ok)
r = novo(sup, "maria.secretaria", nome="Maria"); t("suporte cadastra o primeiro administrador", r.status_code == 201, r.get_data(as_text=True))
maria_id = r.get_json()["id"]
maria, ok = entrar("maria.secretaria", "Senha-123456"); t("o primeiro administrador entra", ok)
t("senha provisória obriga a troca antes de usar o sistema", maria.get("/api/usuarios").status_code == 403 and maria.get("/").headers.get("Location", "").endswith("/minha-senha"))
t("exige a senha atual, a confirmação e uma senha diferente", all(trocar(maria, *a).status_code == 400 for a in (("errada-999", "Pessoal-12345"), ("Senha-123456", "Pessoal-12345", "Outra-12345"), ("Senha-123456", "Senha-123456"))))
outra, _ = entrar("maria.secretaria", "Senha-123456", "10.0.0.7")
t("troca a própria senha", trocar(maria, "Senha-123456", "Pessoal-12345").status_code == 302 and maria.get("/api/usuarios").status_code == 200)
t("as outras sessões caem", outra.get("/api/meta").status_code == 401)
t("auditoria da troca, sem a senha", len(q("SELECT 1 FROM auditoria WHERE operacao='senha_propria_alterada' AND usuario_id=%s", (maria_id,))) == 1
  and not q("SELECT 1 FROM auditoria a WHERE a::text LIKE '%%Pessoal-12345%%' OR a::text LIKE '%%Senha-123456%%'"))
r = novo(maria, "joao.pastor", nome="João"); t("administrador cria outro administrador", r.status_code == 201, r.get_data(as_text=True))
with A.conn() as c: cg = c.execute("INSERT INTO congregacoes(nome) VALUES('Sede') RETURNING id").fetchone()["id"]
r = novo(maria, "ana.auxiliar", "usuario", "Ana", congs=[cg]); t("administrador cria usuário comum", r.status_code == 201, r.get_data(as_text=True))
ana_id = r.get_json()["id"]
ana, ok = entrar("ana.auxiliar", "Senha-123456"); t("usuário comum entra", ok)
trocar(ana, "Senha-123456", "Ana-pessoal-1")
with A.conn() as c:
    outra_cg = c.execute("INSERT INTO congregacoes(nome) VALUES('Filial') RETURNING id").fetchone()["id"]
    ids = [c.execute("INSERT INTO membros(nome,nome_busca,congregacao_id) VALUES(%s,%s,%s) RETURNING id", (n, n.lower(), g)).fetchone()["id"] for n, g in (("Visivel Silva", cg), ("Oculto Souza", outra_cg))]
lista_m = ana.get("/api/membros").get_data(as_text=True)
t("usuário comum lista só a própria congregação", "Visivel" in lista_m and "Oculto" not in lista_m, lista_m[:300])
t("... e não abre membro de outra pelo endereço", ana.get(f"/api/membros/{ids[1]}").status_code in (403, 404) and ana.get(f"/api/membros/{ids[0]}").status_code == 200)
t("usuário comum não lista nem cria usuários", ana.get("/api/usuarios").status_code == 403 and novo(ana, "x.y").status_code == 403)
r = api(maria, "put", f"/api/usuarios/{ana_id}", nome="Ana", perfil="usuario", ativo=False, congregacoes=[cg])
t("administrador desativa a conta; a sessão da pessoa cai na hora", r.status_code == 200 and ana.get("/api/meta").status_code == 401)
api(maria, "put", f"/api/usuarios/{ana_id}", nome="Ana", perfil="usuario", ativo=True, congregacoes=[cg])
for login in ("admin", "Admin", "zack", "SUPORTE", "Maria.Secretaria"):
    t(f"login '{login}' é recusado", novo(maria, login).status_code in (400, 403))

print("== Proteção da conta suporte ==")
antes = contas()[0]; sid = antes["id"]
r = api(maria, "put", f"/api/usuarios/{sid}", nome="Outro", perfil="usuario", ativo=False, senha="Invasao-123")
t("administrador da igreja não altera nem desativa (403)", r.status_code == 403 and contas()[0] == antes)
t("tentativa auditada", len(q("SELECT 1 FROM auditoria WHERE operacao='alteracao_conta_tecnica_negada' AND usuario_id=%s", (maria_id,))) == 1)
t("não há rota de exclusão", api(maria, "delete", f"/api/usuarios/{sid}").status_code >= 400 and contas()[0] == antes)
r = api(maria, "post", f"/api/membros/999999/acesso/revogar"); t("rotas do portal não atingem a conta suporte", contas()[0] == antes)
for nome, sql in (("excluir", "DELETE FROM usuarios WHERE login='suporte'"), ("renomear", "UPDATE usuarios SET login='x' WHERE login='suporte'"),
                  ("desativar", "UPDATE usuarios SET ativo=false WHERE login='suporte'"), ("rebaixar", "UPDATE usuarios SET perfil='usuario' WHERE login='suporte'"),
                  ("trocar o nome", "UPDATE usuarios SET nome='x' WHERE login='suporte'")):
    t(f"o banco recusa {nome} a conta suporte", sql_recusado(sql) and contas()[0] == antes)
t("o titular não desativa a própria conta", api(sup, "put", f"/api/usuarios/{sid}", nome="Suporte técnico", perfil="admin", ativo=False).status_code == 400)
lista = maria.get("/api/usuarios").get_json()
t("a lista mostra todas as contas e marca só o suporte como protegido",
  len(lista) == len(contas()) and [x["login"] for x in lista if x["suporte"]] == ["suporte"], lista)
t("o titular não troca a senha sem informar a atual", api(sup, "put", f"/api/usuarios/{sid}", nome="Suporte técnico", perfil="admin", ativo=True, senha="Pela-tela-123").status_code == 400)
t("o titular troca a própria senha", trocar(sup, SENHA_SUP, "Pela-tela-123").status_code == 302 and entrar("suporte", "Pela-tela-123", "10.0.0.8")[1])
t("auditoria identifica o Suporte técnico", q("SELECT perfil FROM auditoria WHERE operacao='senha_propria_alterada' AND usuario_id=%s", (sid,))[0]["perfil"] == "suporte")

print("== Força bruta, bloqueio e recuperação ==")
for i in range(12): entrar("suporte", "errada-999", ip=f"10.9.{i}.1")
t("tentativas de terceiros não bloqueiam o suporte", not contas()[0]["bloqueado"] and entrar("suporte", "Pela-tela-123", "10.0.0.2")[1])
for i in range(5): entrar("suporte", "errada-999", ip="10.8.8.8")
t("a origem insistente é recusada (limite por IP)", not entrar("suporte", "Pela-tela-123", "10.8.8.8")[1])
t("o banco recusa bloquear o suporte", sql_recusado("UPDATE usuarios SET bloqueado=true WHERE login='suporte'"))
for i in range(5): entrar("ana.auxiliar", "errada-999", ip="10.7.7.7")
t("conta da igreja é bloqueada após 5 erros", not entrar("ana.auxiliar", "Ana-pessoal-1", "10.0.0.3")[1])
maria, _ = entrar("maria.secretaria", "Pessoal-12345", "10.0.0.4")
t("administrador desbloqueia", api(maria, "post", f"/api/usuarios/{ana_id}/desbloquear").status_code == 200 and entrar("ana.auxiliar", "Ana-pessoal-1", "10.0.0.5")[1])
r = api(maria, "put", f"/api/usuarios/{ana_id}", nome="Ana", perfil="usuario", ativo=True, senha="Provisoria-99", congregacoes=[cg])
ana, ok = entrar("ana.auxiliar", "Provisoria-99", "10.0.0.6")
t("redefinição pelo administrador gera senha provisória", r.status_code == 200 and ok and ana.get("/api/membros").status_code == 403)

print("== Banco de instalação anterior ==")
zerar()
with A.conn() as c:   # banco como o das versões anteriores: migrations até 026 e contas antigas
    c.execute("CREATE TABLE schema_migrations(arquivo text PRIMARY KEY)")
    for f in sorted(os.listdir(os.path.join(BASE, "migrations"))):
        if f < "027":
            c.execute(open(os.path.join(BASE, "migrations", f), encoding="utf-8").read()); c.execute("INSERT INTO schema_migrations VALUES(%s)", (f,))
    for x in ("admin", "zack"): c.execute("INSERT INTO usuarios(nome,login,senha_hash,perfil) VALUES(%s,%s,'h','admin')", (x, x))
antigo = contas()
r = cli("migrate"); t("migrate recusa o banco com contas antigas", r.returncode != 0 and "instalação anterior" in r.stderr, r.stderr[-300:])
t("o banco antigo fica intacto (contas, sem suporte, sem 027)",
  contas() == antigo and not q("SELECT 1 FROM schema_migrations WHERE arquivo LIKE '027%%'"))
r = cli("check"); t("python app.py check falha nesse banco (impede a subida no Render)", r.returncode != 0 and "027" in r.stderr)

print(f"\n{sum(res)}/{len(res)} testes passaram.")
zerar()
sys.exit(0 if all(res) else 1)

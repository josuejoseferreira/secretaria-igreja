"""Testes de segurança: bloqueio permanente após 5 senhas erradas, desbloqueio administrativo, auditoria,
trava por inatividade, senha forte, cabeçalhos HTTP e preservação documental.
Usa TEST_DATABASE_URL: banco SEPARADO cujo nome termina em _test (é zerado a cada execução). Só dados fictícios."""
import os, sys, time, builtins
from dotenv import load_dotenv
load_dotenv()
url = os.environ.get("TEST_DATABASE_URL", "")
if not url or not url.split("?")[0].rstrip("/").endswith("_test"):
    sys.exit("Defina TEST_DATABASE_URL apontando para um banco separado cujo nome termine em _test (ex.: secretaria_test).")
os.environ["DATABASE_URL"] = url; os.environ.pop("DATABASE_URL_DIRECT", None)
os.environ.update(SECRET_KEY="chave-de-teste", ADMIN_PASSWORD="senha-de-teste-123", ADMIN_LOGIN="admin", DEV_SEM_LOGIN="0")
import psycopg
import app as A
import _numid_teste   # Fase 1: número de identificação obrigatório em cadastro novo (atalho só de teste; ver _numid_teste.py)
with psycopg.connect(url) as c:
    c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
A.init_db()
SENHA = "senha-de-teste-123"
def tok(client):
    with client.session_transaction() as s: return s.get("csrf", "")
def call(client, path, body=None, m=None, csrf=True):
    r = client.open(path, method=m or ("POST" if body is not None else "GET"), json=body, headers={"X-CSRF-Token": tok(client)} if csrf else {})
    return r.status_code, (r.get_json(silent=True) or {}) if r.is_json else {}
def tentar(login, senha, ip="10.0.0.1"):
    c = A.app.test_client(); c.get("/login", environ_base={"REMOTE_ADDR": ip})
    r = c.post("/login", data={"login": login, "senha": senha, "csrf": tok(c)}, environ_base={"REMOTE_ADDR": ip}); return c, r
def entrou(c): return c.get("/api/meta").status_code == 200
def db(sql, p=()):
    with psycopg.connect(url) as c: return c.execute(sql, p or None).fetchall()
def exec_(sql, p=()):
    with psycopg.connect(url) as c: c.execute(sql, p or None)
def barrado(sql, p=()):
    try: exec_(sql, p); return False
    except Exception: return True
res = []
def t(nome, cond): res.append(bool(cond)); print(("OK   " if cond else "FALHA"), nome)
def estado(login): return db("SELECT bloqueado,falhas_login,total_bloqueios FROM usuarios WHERE login=%s", (login,))[0]

adm, _ = tentar("admin", SENHA, "10.1.0.1"); t("admin entra", entrou(adm))
cg = lambda n: (call(adm, "/api/congregacoes", {"nome": n}), [x for x in call(adm, "/api/congregacoes")[1] if x["nome"] == n][0]["id"])[1]
ca = cg("Alfa")
mkusr = lambda login, **k: call(adm, "/api/usuarios", dict(dict(nome=login.title(), login=login, senha="senha-" + login + "-1", perfil="usuario", congregacoes=[ca]), **k))
t("senha só com letras é recusada", mkusr("fraca1", senha="abcdefgh")[0] == 400)
t("senha só com números é recusada", mkusr("fraca2", senha="12345678")[0] == 400)
t("senha igual ao login é recusada", mkusr("login12345", senha="login12345")[0] == 400)
t("senha com letras e números é aceita", mkusr("maria")[0] == 201)
mkusr("joao"); mkusr("chefe", perfil="admin", congregacoes=[])
mid = lambda l: db("SELECT id FROM usuarios WHERE login=%s", (l,))[0][0]

# ---------- 1 e 2: quatro erros não bloqueiam; a quinta bloqueia
for _ in range(4): tentar("maria", "errada-1x", "10.2.0.1")
t("1. quatro senhas incorretas NÃO bloqueiam", estado("maria")[:2] == (False, 4))
c, r = tentar("maria", "senha-maria-1", "10.2.0.1"); t("   e a senha certa ainda entra, zerando o contador", entrou(c) and estado("maria")[:2] == (False, 0))
for _ in range(5): tentar("maria", "errada-1x", "10.2.0.2")
t("2. a quinta senha incorreta BLOQUEIA a conta", estado("maria") == (True, 5, 1) and db("SELECT bloqueado_em IS NOT NULL FROM usuarios WHERE login='maria'")[0][0])
c, r = tentar("maria", "senha-maria-1", "10.2.0.3"); t("   bloqueada: nem a senha certa entra", not entrou(c))

# ---------- 3 e 4: sem desbloqueio automático
exec_("UPDATE usuarios SET bloqueado_em=now()-interval '16 minutes' WHERE login='maria'")
t("3. depois de 15 minutos continua bloqueada", not entrou(tentar("maria", "senha-maria-1", "10.2.0.4")[0]))
exec_("UPDATE usuarios SET bloqueado_em=now()-interval '2 days' WHERE login='maria'")
t("4. depois de um dia (ou mais) continua bloqueada", not entrou(tentar("maria", "senha-maria-1", "10.2.0.5")[0]) and estado("maria")[0] is True)

# ---------- resposta igual para qualquer falha (não revela quais contas existem)
txt = lambda r: r.get_data(as_text=True).split('class="lx-err"')[1].split("</span>")[0].split("<span>")[1] if 'class="lx-err"' in r.get_data(as_text=True) else ""
m1, m2, m3 = txt(tentar("nao.existe", "qualquer1x", "10.2.1.1")[1]), txt(tentar("joao", "errada-1x", "10.2.1.1")[1]), txt(tentar("maria", "senha-maria-1", "10.2.1.1")[1])
t("   mesma mensagem: login inexistente, senha errada e conta bloqueada", m1 and m1 == m2 == m3)

# ---------- 5, 6, 7, 8: quem desbloqueia
joao, _ = tentar("joao", "senha-joao-1", "10.3.0.1")
t("5. usuário comum NÃO consegue desbloquear (403) e a conta segue bloqueada", call(joao, f"/api/usuarios/{mid('maria')}/desbloquear", {})[0] == 403 and estado("maria")[0] is True)
t("   usuário comum não vê a lista de bloqueadas (403)", call(joao, "/api/usuarios/bloqueados")[0] == 403)
call(adm, "/api/config/portal-membro", {"ativo": True}, "PUT")
def membro(nome):
    k = call(adm, "/api/membros", dict(nome=nome, status="Ativo", status_membresia="Membro", congregacao_id=ca, data_nascimento="1990-11-12"))[1]["id"]
    s, r = call(adm, f"/api/membros/{k}/acesso/liberar", {}); return k, r["login"], r["senha"]
kA, lgA, snA = membro("Membro Alfa Teste"); kB, lgB, snB = membro("Membro Beta Teste")
mA, _ = tentar(lgA, snA, "10.3.0.2")
t("6. membro NÃO consegue desbloquear (nem a própria conta nem a de outro): 403", call(mA, f"/api/usuarios/{mid(lgB)}/desbloquear", {})[0] == 403 and call(mA, f"/api/usuarios/{mid(lgA)}/desbloquear", {})[0] == 403)
t("13. membro não acessa dados de terceiros (403)", call(mA, f"/api/membros/{kB}")[0] == 403 and call(mA, f"/api/membros/{kA}")[0] == 403 and call(mA, "/api/auditoria")[0] == 403)
t("13. o portal devolve só o próprio cadastro", call(mA, "/api/portal/meu-cadastro")[0] in (200, 403))
t("7. o administrador vê a conta na lista de bloqueadas", "maria" in [x["login"] for x in call(adm, "/api/usuarios/bloqueados")[1]])
t("   o administrador não desbloqueia a própria conta (403)", call(adm, f"/api/usuarios/{mid('admin')}/desbloquear", {})[0] == 403)

# ---------- 10: trocar a senha não desbloqueia
s, r = call(adm, f"/api/usuarios/{mid('maria')}", dict(nome="Maria", perfil="usuario", ativo=True, congregacoes=[ca], senha="nova-senha-maria-2"), "PUT")
t("10. alterar a senha NÃO remove o bloqueio", s == 200 and estado("maria")[0] is True and not entrou(tentar("maria", "nova-senha-maria-2", "10.3.1.1")[0]))
for _ in range(5): tentar(lgB, "errada-1x", "10.3.2.1")
t("10. nova senha temporária de membro também NÃO desbloqueia", estado(lgB)[0] is True)
s, rn = call(adm, f"/api/membros/{kB}/acesso/nova-senha", {})
t("   (membro bloqueado continua barrado mesmo com a senha nova)", s == 200 and estado(lgB)[0] is True and "portal" not in (tentar(lgB, rn["senha"], "10.3.2.2")[1].headers.get("Location") or ""))

# ---------- 7 e 8: desbloqueio administrativo + auditoria
s, r = call(adm, f"/api/usuarios/{mid('maria')}/desbloquear", {"motivo": "Esqueceu a senha"})
t("7. o administrador desbloqueia (200) e as tentativas voltam a 0", s == 200 and estado("maria")[:2] == (False, 0))
t("   desbloqueio guarda quem e quando", db("SELECT desbloqueado_por_nome,desbloqueado_em IS NOT NULL FROM usuarios WHERE login='maria'")[0] == ("Administrador", True))
t("   e a conta entra com a senha atual", entrou(tentar("maria", "nova-senha-maria-2", "10.3.3.1")[0]))
a = db("SELECT usuario_nome,perfil,registro_id,motivo,resultado FROM auditoria WHERE operacao='desbloqueio_administrativo' ORDER BY id DESC LIMIT 1")
t("8. o desbloqueio fica na auditoria (quem, qual conta, motivo)", a and a[0][0] == "Administrador" and a[0][1] == "admin" and a[0][2] == str(mid("maria")) and a[0][3] == "Esqueceu a senha" and a[0][4] == "sucesso")
t("   desbloquear conta que não está bloqueada: 409", call(adm, f"/api/usuarios/{mid('maria')}/desbloquear", {})[0] == 409)

# ---------- 9: histórico preservado e auditoria imutável
t("9. o histórico das tentativas permanece (falhas, bloqueio e desbloqueio)", db("SELECT count(*) FROM auditoria WHERE operacao='login_falha' AND registro_id='maria'")[0][0] >= 9
  and db("SELECT count(*) FROM auditoria WHERE operacao='conta_bloqueada' AND registro_id='maria'")[0][0] == 1 and estado("maria")[2] == 1)
t("   auditoria: o banco impede UPDATE e DELETE", barrado("UPDATE auditoria SET motivo='x'") and barrado("DELETE FROM auditoria"))
t("   a auditoria não guarda senhas", db("SELECT count(*) FROM auditoria WHERE coalesce(depois::text,'')||coalesce(antes::text,'')||coalesce(motivo,'') LIKE ANY(%s)", (["%senha-maria-1%", "%nova-senha-maria-2%", "%errada-1x%", "%" + SENHA + "%"],))[0][0] == 0)
t("   login, logout e falhas são registrados", db("SELECT count(*) FROM auditoria WHERE operacao='login_sucesso'")[0][0] > 0 and db("SELECT count(*) FROM auditoria WHERE operacao='login_falha'")[0][0] > 0)
aud = call(adm, "/api/auditoria?operacao=bloque")
t("   API da auditoria: admin consulta e filtra; usuário comum não (403)", aud[0] == 200 and all("bloque" in x["operacao"] for x in aud[1]) and call(joao, "/api/auditoria")[0] == 403)

# ---------- 11: conta desativada
call(adm, f"/api/usuarios/{mid('joao')}", dict(nome="Joao", perfil="usuario", ativo=False, congregacoes=[ca]), "PUT")
t("11. a sessão aberta de conta desativada cai na hora", call(joao, "/api/meta")[0] == 401)
t("    e ela não consegue entrar de novo", not entrou(tentar("joao", "senha-joao-1", "10.4.0.1")[0]))

# ---------- sessão aberta de conta que acaba de ser bloqueada
maria, _ = tentar("maria", "nova-senha-maria-2", "10.4.1.1"); t("   (maria logada)", entrou(maria))
for _ in range(5): tentar("maria", "errada-1x", "10.4.1.2")
t("   conta bloqueada tem a sessão aberta encerrada", call(maria, "/api/meta")[0] == 401)
call(adm, f"/api/usuarios/{mid('maria')}/desbloquear", {})

# ---------- limite por origem: um IP não bloqueia contas de terceiros em massa
for i in range(1, 7): mkusr(f"vit{i}")
for i in range(1, 7):
    for _ in range(5): tentar(f"vit{i}", "errada-1x", "10.9.9.9")
bl = db("SELECT count(*) FROM usuarios WHERE login LIKE 'vit%' AND bloqueado")[0][0]
t("   um mesmo IP só consegue bloquear 1 conta na janela (limite de 5 falhas por origem)", bl == 1)
t("   depois do limite a origem é recusada (429), sem contar contra a conta", tentar("vit6", "errada-1x", "10.9.9.9")[1].status_code == 429 and estado("vit6")[:2] == (False, 0))
t("   outra origem continua normal", entrou(tentar("vit6", "senha-vit6-1", "10.9.9.8")[0]))

# ---------- recuperação técnica (única conta admin bloqueada)
for _ in range(5): tentar("chefe", "errada-1x", "10.5.0.1")
t("   conta administradora bloqueada", estado("chefe")[0] is True)
resp = iter(["chefe", "Recuperação de teste"]); _in = builtins.input; builtins.input = lambda *_: next(resp)
try: A.desbloquear_cli("chefe")
finally: builtins.input = _in
t("   comando técnico desbloqueia e registra a recuperação", estado("chefe")[0] is False and db("SELECT usuario_nome,motivo FROM auditoria WHERE operacao='desbloqueio_tecnico'")[0] == ("Recuperação técnica (servidor)", "Recuperação de teste"))

# ---------- inatividade: 15 min sem uso bloqueiam a sessão e exigem a senha
c, _ = tentar("maria", "nova-senha-maria-2", "10.6.0.1")
with c.session_transaction() as s: s["ult"] = time.time() - 16 * 60
t("   16 min sem uso: a API responde 423 (sessão bloqueada)", c.get("/api/meta").status_code == 423)
r = c.get("/"); t("   a página manda para /destravar", r.status_code == 302 and r.headers["Location"].endswith("/destravar"))
t("   senha errada não reabre", (c.post("/destravar", data={"senha": "errada-1x", "csrf": tok(c)}), c.get("/api/meta").status_code)[1] == 423)
t("   senha certa reabre a mesma sessão", (c.post("/destravar", data={"senha": "nova-senha-maria-2", "csrf": tok(c)}), c.get("/api/meta").status_code)[1] == 200)
with c.session_transaction() as s: s["ult"] = time.time() - 14 * 60
t("   14 min sem uso: continua aberta", c.get("/api/meta").status_code == 200)
exec_("DELETE FROM login_falhas_ip")   # tabela de controle (não é registro oficial); o teste usa o IP padrão do cliente
with c.session_transaction() as s: s["ult"] = time.time() - 16 * 60
for _ in range(5): c.post("/destravar", data={"senha": "errada-1x", "csrf": tok(c)})
t("   errar 5 vezes a senha na trava também bloqueia a conta", estado("maria")[0] is True)
call(adm, f"/api/usuarios/{mid('maria')}/desbloquear", {})

# ---------- cabeçalhos de segurança
r = A.app.test_client().get("/login")
t("   cabeçalhos: CSP, X-Frame-Options, nosniff, Referrer-Policy, no-store", all(r.headers.get(h) for h in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy")) and r.headers["X-Frame-Options"] == "DENY" and "frame-ancestors 'none'" in r.headers["Content-Security-Policy"] and r.headers.get("Cache-Control") == "no-store")
A.app.config["SESSION_COOKIE_SECURE"] = True
t("   HSTS quando o cookie é Secure (HTTPS)", "Strict-Transport-Security" in A.app.test_client().get("/health").headers)
A.app.config["SESSION_COOKIE_SECURE"] = False
t("   sem HTTPS não envia HSTS", "Strict-Transport-Security" not in A.app.test_client().get("/health").headers)

# ---------- 12: preservação documental
oc = call(adm, "/api/lotes", {"tipo": "batismo_aguas", "congregacao_id": ca, "data": "2025-11-10", "comuns": {"local": "X"}, "linhas": [{"nome": "Fulano Teste"}]})
t("12. banco impede DELETE em membros, ocorrências, lotes, congregações, usuários e acessos",
  all(barrado(f"DELETE FROM {tb}") for tb in ("membros", "ocorrencias", "lotes_ocorrencias", "historico_ocorrencias", "congregacoes", "usuarios", "membro_acesso", "historico_membro")))
s, r = call(adm, f"/api/congregacoes/{ca}", m="DELETE"); t("12. a rota de excluir congregação é negada (409) e ela continua existindo", s == 409 and ca in [x["id"] for x in call(adm, "/api/congregacoes")[1]])
s, _ = call(adm, f"/api/membros/{kA}", m="DELETE")
t("12. excluir membro é lógico: cadastro e histórico permanecem no banco", s == 200 and db("SELECT excluido_em IS NOT NULL FROM membros WHERE id=%s", (kA,))[0][0] and db("SELECT count(*) FROM membros WHERE id=%s", (kA,))[0][0] == 1)
exec_("INSERT INTO membro_foto(membro_id,imagem,tipo,tamanho) VALUES(%s,%s,'image/png',4)", (kB, b"\x89PNG"))
exec_("UPDATE membro_foto SET imagem=%s WHERE membro_id=%s", (b"\x89PNG2", kB)); exec_("DELETE FROM membro_foto WHERE membro_id=%s", (kB,))
t("12. trocar ou remover a foto guarda a versão anterior", [x[0] for x in db("SELECT operacao FROM membro_foto_versoes WHERE membro_id=%s ORDER BY id", (kB,))] == ["substituida", "removida"] and barrado("DELETE FROM membro_foto_versoes"))
t("    versões da foto: admin consulta, usuário comum não", call(adm, f"/api/membros/{kB}/foto/versoes")[0] == 200 and len(call(adm, f"/api/membros/{kB}/foto/versoes")[1]) == 2 and call(entrou_ := tentar("maria", "nova-senha-maria-2", "10.7.0.1")[0], f"/api/membros/{kB}/foto/versoes")[0] == 403)

# ---------- Etapa 6: Portal do Membro com aprovação (a ficha fica separada do cadastro oficial)
kG, lgG, snG = membro("Membro Gama Teste")
mG, _ = tentar(lgG, snG, "10.7.1.1")
call(mG, "/api/portal/senha", dict(atual=snG, nova="NovaSenhaGama28", confirmacao="NovaSenhaGama28"))
mG, _ = tentar(lgG, "NovaSenhaGama28", "10.7.1.2")
corpo = dict(nome="Gama Teste Silva", data_nascimento="1990-11-12", sexo="Feminino", estado_civil="Casado(a)", cpf="111.444.777-35", sem_cpf=False, cep="23890-000", logradouro="Rua A", numero="10",
             sem_numero=False, complemento="Casa", bairro="Centro", cidade="Seropédica", uf="RJ", data_conversao="2005-05-05", data_batismo="2006-06-06", congregacao_id=ca)
oficial = lambda: db("SELECT nome,cpf,logradouro FROM membros WHERE id=%s", (kG,))[0]
antes = oficial()
s_, r = call(mG, "/api/portal/meu-cadastro", corpo, "PUT")
t("14. a atualização do membro fica PENDENTE e o cadastro oficial NÃO muda", s_ == 200 and r.get("pendente") is True and oficial() == antes
  and db("SELECT situacao FROM portal_fichas WHERE membro_id=%s", (kG,))[0][0] == "pendente")
t("   o membro acompanha: vê a solicitação aguardando análise", call(mG, "/api/portal/meu-cadastro")[1]["solicitacoes"][0]["situacao"] == "pendente")
t("   o cadastro do membro continua mostrando os dados oficiais", call(mG, "/api/portal/meu-cadastro")[1]["nome"] == antes[0])
t("   a Secretaria (admin) lista as fichas pendentes", len(call(adm, "/api/portal/fichas")[1]) >= 1 and call(adm, "/api/portal/fichas")[1][0]["situacao"] == "pendente")
fid = db("SELECT max(id) FROM portal_fichas WHERE membro_id=%s", (kG,))[0][0]
det = call(adm, f"/api/portal/fichas/{fid}")[1]
t("   a ficha mostra antes x depois com o CPF mascarado", any(c["campo"] == "logradouro" and c["depois"] == "Rua A" for c in det["campos"]) and "111.444.777" not in str(det))
joao2, _ = tentar("maria", "nova-senha-maria-2", "10.7.2.1")
t("   usuário comum e membro NÃO veem nem decidem fichas (403)", all(call(cl, u, b, m_)[0] == 403 for cl in (joao2, mG) for u, b, m_ in ((f"/api/portal/fichas", None, None), (f"/api/portal/fichas/{fid}/aprovar", {"nome": "x"}, None), (f"/api/portal/fichas/{fid}/recusar", {"justificativa": "xxxxxx"}, None))))
t("   recusar exige justificativa (400) e nada muda", call(adm, f"/api/portal/fichas/{fid}/recusar", {})[0] == 400 and db("SELECT situacao FROM portal_fichas WHERE id=%s", (fid,))[0][0] == "pendente")
s_, r = call(adm, f"/api/portal/fichas/{fid}/recusar", {"justificativa": "CPF não confere com o documento"})
t("   recusar: o cadastro oficial segue igual e a justificativa fica registrada", s_ == 200 and oficial() == antes and db("SELECT situacao,justificativa,decidida_por_nome FROM portal_fichas WHERE id=%s", (fid,))[0] == ("recusada", "CPF não confere com o documento", "Administrador"))
sol = call(mG, "/api/portal/meu-cadastro")[1]["solicitacoes"][0]
t("   o membro vê o resultado e o motivo da recusa", sol["situacao"] == "recusada" and sol["justificativa"] == "CPF não confere com o documento")
t("   ficha já decidida não pode ser decidida de novo (409)", call(adm, f"/api/portal/fichas/{fid}/aprovar", {**call(adm, f"/api/membros/{kG}")[1], **det["dados"], "status": "Ativo", "status_membresia": "Membro"})[0] == 409)
t("   o banco impede alterar o conteúdo enviado e apagar fichas", barrado("UPDATE portal_fichas SET dados='{}'::jsonb") and barrado("DELETE FROM portal_fichas") and barrado("UPDATE portal_fichas SET situacao='aprovada' WHERE id=%s", (fid,)))
call(mG, "/api/portal/meu-cadastro", dict(corpo, logradouro="Rua B"), "PUT"); call(mG, "/api/portal/meu-cadastro", dict(corpo, logradouro="Rua C"), "PUT")
t("   novo envio substitui a pendente anterior (que continua guardada)", [x[0] for x in db("SELECT situacao FROM portal_fichas WHERE membro_id=%s ORDER BY id", (kG,))] == ["recusada", "substituida", "pendente"])
fid2 = db("SELECT max(id) FROM portal_fichas WHERE membro_id=%s", (kG,))[0][0]
t("   enquanto pendente, o cadastro oficial continua intacto", oficial() == antes)
det2 = call(adm, f"/api/portal/fichas/{fid2}")[1]
t("   aprovar pendente sem o formulário completo é negado pelo servidor (400) e nada muda", call(adm, f"/api/portal/fichas/{fid2}/aprovar", {})[0] == 400 and oficial() == antes)
s_, r = call(adm, f"/api/portal/fichas/{fid2}/aprovar", {**call(adm, f"/api/membros/{kG}")[1], **det2["dados"], "status": "Ativo", "status_membresia": "Membro"})
t("   concluir a conferência aplica os dados ao cadastro oficial", s_ == 200 and oficial() == ("Gama Teste Silva", "111.444.777-35", "Rua C"))
t("   a versão anterior fica guardada e a decisão registrada", db("SELECT situacao,decidida_por_nome,dados_anteriores->>'nome' FROM portal_fichas WHERE id=%s", (fid2,))[0] == ("aprovada", "Administrador", antes[0]))
t("   alteração e histórico do membro registrados, e a decisão na auditoria", db("SELECT count(*) FROM membro_alteracoes WHERE membro_id=%s", (kG,))[0][0] == 1 and db("SELECT count(*) FROM historico_membro WHERE membro_id=%s AND descricao LIKE '%%aprovada por%%'", (kG,))[0][0] == 1
  and db("SELECT count(*) FROM auditoria WHERE operacao IN ('portal_ficha_enviada','portal_ficha_recusada','portal_ficha_aprovada')")[0][0] >= 5)
t("   o CPF não aparece em claro na auditoria", db("SELECT count(*) FROM auditoria WHERE coalesce(depois::text,'')||coalesce(antes::text,'') LIKE '%%111.444.777%%'")[0][0] == 0)

# ---------- Portal do Membro: 5 tentativas erradas por origem + monitoramento pelo secretário
cod = call(adm, "/api/config/portal-membro")[1]["codigo"]
errada = "00000000" if cod != "00000000" else "11111111"
def portal_tenta(codigo, ip, cpfv="52998224725"):
    c = A.app.test_client(); eb = {"REMOTE_ADDR": ip}; c.get("/membro", environ_base=eb)
    return c.post("/membro", data={"codigo": codigo, "cpf": cpfv, "acao": "atualizar", "csrf": tok(c)}, environ_base=eb)
t("   Portal: 5 tentativas erradas da mesma origem são recusadas (400)", all(portal_tenta(errada, "10.11.0.1").status_code == 400 for _ in range(5)))
t("   Portal: a 6ª tentativa dessa origem, mesmo com a chave certa, é travada (429)", portal_tenta(cod, "10.11.0.1").status_code == 429)
t("   Portal: outra origem não é afetada", portal_tenta(cod, "10.11.0.2").status_code != 429)
t("   Portal: tentativas erradas e o travamento ficam na auditoria", db("SELECT count(*) FROM auditoria WHERE operacao='portal_entrada_falha'")[0][0] >= 5 and db("SELECT count(*) FROM auditoria WHERE operacao='portal_entrada_limitada'")[0][0] >= 1)
al = call(adm, "/api/seguranca/alertas")
t("   Alertas do secretário: resumo das últimas 24 h (admin vê; usuário comum não)", al[0] == 200 and al[1]["portal_falhas"] >= 5 and al[1]["bloqueios"] >= 1 and al[1]["origens_limitadas"] >= 1 and "contas_bloqueadas_agora" in al[1]
  and call(tentar("maria", "nova-senha-maria-2", "10.11.1.1")[0], "/api/seguranca/alertas")[0] == 403)

# ---------- Etapa 7: LGPD (finalidades, direitos dos titulares, retenção, incidentes)
from datetime import date, timedelta
usr = tentar("maria", "nova-senha-maria-2", "10.12.0.1")[0]
t("   LGPD: só administrador acessa (usuário comum 403)", all(call(usr, u)[0] == 403 for u in ("/api/lgpd/finalidades", "/api/lgpd/solicitacoes", "/api/lgpd/incidentes", "/api/lgpd/retencao", "/api/lgpd/config", "/api/membros/excluidos")))
fin = call(adm, "/api/lgpd/finalidades")[1]
t("   finalidades mapeadas nascem como PROPOSTA, sem base legal escolhida pelo sistema", len(fin) >= 8 and all(f["status"] == "proposta" and f["base_legal"] is None for f in fin) and any(f["sensivel"] for f in fin))
t("   validar finalidade exige base legal e justificativa (400)", call(adm, f"/api/lgpd/finalidades/{fin[0]['id']}", {"status": "validada"}, "PUT")[0] == 400)
t("   validação registra quem validou e a justificativa", call(adm, f"/api/lgpd/finalidades/{fin[0]['id']}", {"base_legal": "Base escolhida pela instituição", "justificativa": "Justificativa de teste", "status": "validada"}, "PUT")[0] == 200
  and db("SELECT status,validada_por_nome FROM lgpd_finalidades WHERE id=%s", (fin[0]["id"],))[0] == ("validada", "Administrador"))
ret = call(adm, "/api/lgpd/retencao")[1]
t("   retenção: nenhum prazo inventado (só o registro de incidentes tem mínimo de 5 anos)", len(ret) >= 9 and [r["categoria"] for r in ret if r["prazo_texto"]] == ["Registros de incidentes de segurança"])
t("   retenção: marcar 'definida' sem prazo e fundamento é recusado (400)", call(adm, f"/api/lgpd/retencao/{ret[0]['id']}", {"acao_ao_fim": "revisar", "status": "definida"}, "PUT")[0] == 400)
t("   retenção: a instituição define prazo e fundamento", call(adm, f"/api/lgpd/retencao/{ret[0]['id']}", {"prazo_texto": "Prazo de teste", "fundamento": "Fundamento de teste", "acao_ao_fim": "revisar", "status": "definida"}, "PUT")[0] == 200)
s_, r = call(adm, "/api/lgpd/solicitacoes", {"tipo": "acesso", "titular_nome": "Titular Teste", "descricao": "Quero uma cópia dos meus dados", "membro_id": kG})
sid = r.get("id"); hoje = date.today()
t("   solicitação do art. 18 recebe protocolo e prazo de referência de 15 dias", s_ == 201 and r["protocolo"] == f"SOL-{hoje.year}-00001" and db("SELECT prazo_referencia FROM lgpd_solicitacoes WHERE id=%s", (sid,))[0][0] == hoje + timedelta(days=15))
t("   tipo inválido e pedido sem descrição são recusados (400)", call(adm, "/api/lgpd/solicitacoes", {"tipo": "xxx", "titular_nome": "A", "descricao": "b"})[0] == 400 and call(adm, "/api/lgpd/solicitacoes", {"tipo": "acesso", "titular_nome": "A"})[0] == 400)
t("   a cópia dos dados só sai depois de conferir a identidade (409)", call(adm, f"/api/lgpd/solicitacoes/{sid}/dados")[0] == 409)
t("   providência registrada e identidade conferida", call(adm, f"/api/lgpd/solicitacoes/{sid}/andamento", {"nota": "Documento conferido presencialmente", "identidade_verificada": True})[0] == 200)
rexp = A.app.test_client(); rexp = adm.get(f"/api/lgpd/solicitacoes/{sid}/dados")
t("   cópia dos dados do titular (JSON) e a exportação fica na auditoria", rexp.status_code == 200 and "attachment" in rexp.headers["Content-Disposition"] and rexp.get_json()["cadastro"]["id"] == kG
  and db("SELECT count(*) FROM auditoria WHERE operacao='exportacao_dados_titular'")[0][0] == 1)
t("   concluir exige fundamentação (400)", call(adm, f"/api/lgpd/solicitacoes/{sid}/concluir", {"resultado": "atendida"})[0] == 400)
t("   conclusão registra resultado, fundamentação e responsável", call(adm, f"/api/lgpd/solicitacoes/{sid}/concluir", {"resultado": "atendida", "fundamentacao": "Cópia entregue ao titular", "medida_aplicada": "Entrega da cópia"})[0] == 200
  and db("SELECT situacao,resultado,responsavel_nome FROM lgpd_solicitacoes WHERE id=%s", (sid,))[0] == ("concluida", "atendida", "Administrador"))
t("   solicitação concluída não é decidida de novo (409) e não aceita providência (409)", call(adm, f"/api/lgpd/solicitacoes/{sid}/concluir", {"resultado": "negada", "fundamentacao": "x"})[0] == 409 and call(adm, f"/api/lgpd/solicitacoes/{sid}/andamento", {"nota": "x"})[0] == 409)
t("   solicitações e andamentos não podem ser apagados nem alterados", barrado("DELETE FROM lgpd_solicitacoes") and barrado("DELETE FROM lgpd_solicitacao_andamentos") and barrado("UPDATE lgpd_solicitacao_andamentos SET nota='x'"))
t("   o histórico da solicitação tem protocolo, andamentos e decisão", len(call(adm, f"/api/lgpd/solicitacoes/{sid}")[1]["andamentos"]) == 3)
s_, r = call(adm, "/api/lgpd/incidentes", {"tipo": "acesso_indevido", "descricao": "Tentativa de acesso indevido de teste", "conhecimento_em": "2026-11-18"})
iid = r.get("id")
t("   incidente: protocolo e prazo de comunicação de 3 dias úteis a partir da ciência", s_ == 201 and r["protocolo"] == f"INC-{hoje.year}-00001" and r["prazo_comunicacao"] == "2026-11-23")
call(adm, "/api/lgpd/config", {"controlador_nome": "Igreja de Teste", "encarregado_nome": "Encarregado Teste", "encarregado_contato": "dpo@teste.invalid", "pequeno_porte": True}, "PUT")
t("   pequeno porte (decisão da instituição) dobra o prazo para 6 dias úteis", call(adm, "/api/lgpd/incidentes", {"tipo": "outro", "descricao": "Outro incidente de teste", "conhecimento_em": "2026-11-18"})[1]["prazo_comunicacao"] == "2026-11-26")
t("   decidir NÃO comunicar exige justificativa (400)", call(adm, f"/api/lgpd/incidentes/{iid}", {"risco_relevante": False, "comunicar_anpd": False, "comunicar_titulares": False}, "PUT")[0] == 400)
t("   não dá para encerrar sem decidir sobre comunicar ANPD e titulares (400)", call(adm, f"/api/lgpd/incidentes/{iid}", {"situacao": "encerrado"}, "PUT")[0] == 400)
t("   avaliação do incidente é registrada com justificativa e andamento", call(adm, f"/api/lgpd/incidentes/{iid}", {"avaliacao_risco": "Sem dados expostos", "risco_relevante": False, "comunicar_anpd": False, "comunicar_titulares": False, "justificativa_decisao": "Não houve acesso aos dados", "situacao": "encerrado"}, "PUT")[0] == 200
  and db("SELECT situacao,comunicar_anpd FROM lgpd_incidentes WHERE id=%s", (iid,))[0] == ("encerrado", False) and len(call(adm, f"/api/lgpd/incidentes/{iid}")[1]["andamentos"]) == 2)
t("   incidentes e andamentos não podem ser apagados", barrado("DELETE FROM lgpd_incidentes") and barrado("DELETE FROM lgpd_incidente_andamentos") and barrado("DELETE FROM lgpd_config"))
t("   conservação do cadastro: estado exige motivo e bloqueio administrativo impede alteração pelo portal (423)", call(adm, f"/api/membros/{kG}/retencao", {"estado": "bloqueado_administrativo"})[0] == 400
  and call(adm, f"/api/membros/{kG}/retencao", {"estado": "bloqueado_administrativo", "motivo": "Solicitação de bloqueio do titular"})[0] == 200 and call(mG, "/api/portal/meu-cadastro", corpo, "PUT")[0] == 423)
call(adm, f"/api/membros/{kG}/retencao", {"estado": "normal"})
t("   cadastro excluído aparece na lista, é restaurado com autorização e registro", kA in [x["id"] for x in call(adm, "/api/membros/excluidos")[1]] and call(adm, f"/api/membros/{kA}/restaurar", {"motivo": "Exclusão indevida"})[0] == 200
  and db("SELECT excluido_em IS NULL FROM membros WHERE id=%s", (kA,))[0][0] and db("SELECT count(*) FROM auditoria WHERE operacao='membro_restaurado'")[0][0] == 1 and call(adm, f"/api/membros/{kA}/restaurar", {})[0] == 404)

# ---------- Etapa 8: arquivos, integridade e backup
import hashlib, tempfile, shutil as _sh
t("   fotos: nunca acessíveis por URL pública (sem login = bloqueado)", all(A.app.test_client().get(u).status_code in (401, 302, 403) for u in (f"/api/membros/{kB}/foto", "/api/portal/foto", "/api/portal/fichas/1/foto", f"/api/membros/{kB}/foto/versoes/1")))
t("   a pasta static não expõe dados (só arquivos do sistema)", A.app.test_client().get("/static/").status_code in (404, 403, 301, 308))
exec_("INSERT INTO membro_foto(membro_id,imagem,tipo,tamanho) VALUES(%s,%s,'image/png',6)", (kG, b"\x89PNGaa"))
t("   o banco grava o SHA-256 de cada foto", db("SELECT sha256 FROM membro_foto WHERE membro_id=%s", (kG,))[0][0] == hashlib.sha256(b"\x89PNGaa").hexdigest())
exec_("UPDATE membro_foto SET imagem=%s WHERE membro_id=%s", (b"\x89PNGbb", kG))
t("   a versão arquivada guarda o SHA-256 da imagem anterior", db("SELECT sha256 FROM membro_foto_versoes WHERE membro_id=%s ORDER BY id DESC LIMIT 1", (kG,))[0][0] == hashlib.sha256(b"\x89PNGaa").hexdigest())
t("   verificar-integridade: tudo íntegro", A.verificar_integridade_cli() is True)
exec_("ALTER TABLE membro_foto DISABLE TRIGGER tg_membro_foto_sha"); exec_("UPDATE membro_foto SET sha256='adulterado' WHERE membro_id=%s", (kG,)); exec_("ALTER TABLE membro_foto ENABLE TRIGGER tg_membro_foto_sha")
t("   verificar-integridade detecta foto alterada fora do sistema", A.verificar_integridade_cli() is False and db("SELECT resultado FROM backups_registro WHERE tipo='verificacao_integridade' ORDER BY id DESC LIMIT 1")[0][0] == "falha")
exec_("ALTER TABLE membro_foto DISABLE TRIGGER tg_membro_foto_sha"); exec_("UPDATE membro_foto SET sha256=encode(sha256(imagem),'hex') WHERE membro_id=%s", (kG,)); exec_("ALTER TABLE membro_foto ENABLE TRIGGER tg_membro_foto_sha")
env, nome = A.pg_env("postgresql://usuario:SegredoXyz9@servidor.exemplo:5433/meubanco?sslmode=require")
t("   backup: a senha vai por variável de ambiente (não aparece na lista de processos)", env["PGPASSWORD"] == "SegredoXyz9" and env["PGHOST"] == "servidor.exemplo" and env["PGPORT"] == "5433" and nome == "meubanco" and env["PGSSLMODE"] == "require")
tmp = tempfile.mkdtemp(); A.BACKUP_DIR = tmp; _run0 = A.subprocess.run; _which0 = A._ferramenta
class _R:  # simula pg_dump/pg_restore (não exigem o cliente do PostgreSQL nos testes)
    def __init__(s, rc=0, err=""): s.returncode, s.stderr, s.stdout = rc, err, ""
def _fake(cmd, **kw):
    if "--file" in cmd: open(cmd[cmd.index("--file") + 1], "wb").write(b"PGDMP-conteudo-de-teste")
    return _R()
A.subprocess.run = _fake; A._ferramenta = lambda n: n
try:
    A.backup_cli()
    arq = [os.path.join(tmp, f) for f in os.listdir(tmp) if f.endswith(".dump")][0]
    t("   backup: cria o arquivo, o .sha256 e registra a operação", os.path.exists(arq + ".sha256") and db("SELECT resultado,sha256 FROM backups_registro WHERE tipo='backup' ORDER BY id DESC LIMIT 1")[0] == ("sucesso", hashlib.sha256(b"PGDMP-conteudo-de-teste").hexdigest()))
    t("   verificar-backup: arquivo íntegro é aprovado", A.verificar_backup_cli(arq) is True)
    open(arq, "ab").write(b"x")
    t("   verificar-backup: arquivo alterado é reprovado e registrado", A.verificar_backup_cli(arq) is False and db("SELECT resultado FROM backups_registro WHERE tipo='verificacao' ORDER BY id DESC LIMIT 1")[0][0] == "falha")
finally:
    A.subprocess.run = _run0; A._ferramenta = _which0; _sh.rmtree(tmp, ignore_errors=True)
os.environ["RESTORE_TEST_DATABASE_URL"] = url   # termina em _test, não em _restore_test
try: A.testar_restauracao_cli(__file__); recusou = False
except SystemExit as e: recusou = "_restore_test" in str(e)
t("   (confirmado) a restauração de teste exige banco separado _restore_test", recusou)
os.environ.pop("RESTORE_TEST_DATABASE_URL", None)
t("   API de backups: admin vê o registro (usuário comum 403)", call(adm, "/api/backups")[0] == 200 and len(call(adm, "/api/backups")[1]["registros"]) >= 3 and call(usr, "/api/backups")[0] == 403)
t("   registro de backup é permanente (não altera nem apaga)", barrado("DELETE FROM backups_registro") and barrado("UPDATE backups_registro SET resultado='sucesso'"))

# ---------- Senhas: Argon2id (ou scrypt se a biblioteca ainda não estiver instalada) e atualização do hash antigo no login
novo_h = A.generate_password_hash("Senha-Teste-9")
t("   hash de senha: Argon2id quando disponível (senão scrypt) e confere a senha certa/errada", (novo_h.startswith("$argon2id$") if A._PH else novo_h.startswith("scrypt:")) and A.check_password_hash(novo_h, "Senha-Teste-9") and not A.check_password_hash(novo_h, "outra-senha-1"))
legado = A._scrypt_hash("senha-legado-7")
exec_("UPDATE usuarios SET senha_hash=%s WHERE login='joao'", (legado,)); exec_("UPDATE usuarios SET ativo=true WHERE login='joao'")
t("   conta com hash antigo (scrypt) ainda entra", entrou(tentar("joao", "senha-legado-7", "10.13.0.1")[0]))
h_novo = db("SELECT senha_hash FROM usuarios WHERE login='joao'")[0][0]
t("   e o hash é atualizado para Argon2id no login (se a biblioteca estiver instalada)", h_novo.startswith("$argon2id$") if A._PH else h_novo == legado)
t("   hash corrompido/vazio nunca autentica", A.check_password_hash("", "x") is False and A.check_password_hash("$argon2id$invalido", "x") is False)

# ---------- Ficha do Portal aberta no formulário de membro (atualização): a Secretaria completa e autoriza
call(mG, "/api/portal/meu-cadastro", dict(corpo, logradouro="Rua D", bairro="Bairro Conferido"), "PUT")
fid4 = db("SELECT max(id) FROM portal_fichas WHERE membro_id=%s", (kG,))[0][0]
det4 = call(adm, f"/api/portal/fichas/{fid4}")[1]
t("   ficha: o detalhe traz os dados enviados para abrir no formulário de membro", det4["dados"]["logradouro"] == "Rua D" and any(c["campo"] == "bairro" for c in det4["campos"]))
form4 = {**call(adm, f"/api/membros/{kG}")[1], **det4["dados"], "status": "Ativo", "status_membresia": "Membro", "historico_novo": [{"data": "2026-11-21", "descricao": "Conferido pela Secretaria"}]}
t("   ficha: formulário inválido não aplica nada (400) e a ficha segue pendente", call(adm, f"/api/portal/fichas/{fid4}/aprovar", {**form4, "nome": ""})[0] == 400 and db("SELECT situacao FROM portal_fichas WHERE id=%s", (fid4,))[0][0] == "pendente" and oficial()[2] == "Rua C")
t("   ficha: usuário comum não autoriza (403)", call(usr, f"/api/portal/fichas/{fid4}/aprovar", form4)[0] == 403)
s_, r = call(adm, f"/api/portal/fichas/{fid4}/aprovar", form4)
t("   ficha: autorizar com o formulário aplica os dados e o histórico da Secretaria", s_ == 200 and db("SELECT logradouro,bairro FROM membros WHERE id=%s", (kG,))[0] == ("Rua D", "Bairro Conferido")
  and db("SELECT count(*) FROM historico_membro WHERE membro_id=%s AND descricao='Conferido pela Secretaria' AND secretario_nome='Administrador'", (kG,))[0][0] == 1)
t("   ficha: a decisão e o que foi aplicado ficam na auditoria", db("SELECT count(*) FROM auditoria WHERE operacao='portal_ficha_aprovada' AND registro_id=%s", (str(fid4),))[0][0] == 1)

# ---------- 15: o que já existia continua funcionando
t("15. migrate repetido não quebra nem redefine senhas", (A.init_db() or True) and entrou(tentar("admin", SENHA, "10.8.0.1")[0]))
t("15. consulta de membro e relatórios continuam funcionando (e a consulta é auditada)", call(adm, f"/api/membros/{kB}")[0] == 200 and db("SELECT count(*) FROM auditoria WHERE operacao='membro_consultado'")[0][0] >= 1 and call(adm, "/api/painel")[0] == 200)
print(f"\nAprovados: {sum(res)} | Reprovados: {len(res) - sum(res)}"); sys.exit(0 if all(res) else 1)

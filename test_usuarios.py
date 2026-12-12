"""Nomes legíveis e troca de senha no primeiro acesso, no navegador, contra PostgreSQL real (o banco _test é apagado).
    TEST_DATABASE_URL=... python test_usuarios.py     (precisa de: pip install playwright; playwright install chromium)"""
import os, sys, re, time, logging, threading
URL = os.environ.get("TEST_DATABASE_URL", "")
if not URL.split("?")[0].endswith("_test"): sys.exit("Defina TEST_DATABASE_URL com um banco terminado em _test (ele é zerado).")
SENHA = "Senha-suporte-123"
os.environ.update(DATABASE_URL=URL, DATABASE_URL_DIRECT=URL, SECRET_KEY="chave-de-teste", COOKIE_SECURE="0", SUPORTE_LOGIN="suporte", SUPORTE_PASSWORD=SENHA)
import psycopg, app as A
logging.getLogger("werkzeug").setLevel(logging.ERROR)
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright

res = []
def t(nome, ok, extra=""):
    res.append(bool(ok)); print("OK   " if ok else "FALHA", nome, "" if ok else extra)
def q(sql, p=()):
    with A.conn() as c: return c.execute(sql, p).fetchall()
def csrf(c):
    with c.session_transaction() as s: return s.get("csrf", "")
def entrar(login, senha):
    c = A.app.test_client(); c.get("/login")
    r = c.post("/login", data=dict(login=login, senha=senha, csrf=csrf(c)))
    if r.status_code == 302: c.get("/", follow_redirects=True)
    return c, r.status_code == 302
def trocar(c, atual, nova, conf=None):
    return c.post("/minha-senha", data=dict(atual=atual, nova=nova, confirma=nova if conf is None else conf, csrf=csrf(c)))

with psycopg.connect(URL, autocommit=True) as c: c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
A.init_db()
NOME = "Maximiliano Bartolomeu de Albuquerque Vasconcelos Cavalcanti"
INICIAL, NOVA = "Inicial-12345", "Pessoal-67890"

print("== Primeiro acesso ==")
sup, ok = entrar("suporte", SENHA)
t("suporte entra direto, sem troca obrigatória", ok and sup.get("/").status_code == 200)
r = sup.post("/api/usuarios", json=dict(nome=NOME, login="novo.usuario", senha=INICIAL, perfil="admin", ativo=True, congregacoes=[]), headers={"X-CSRF-Token": csrf(sup)})
uid = r.get_json()["id"]
t("usuário novo nasce com troca obrigatória", q("SELECT trocar_senha FROM usuarios WHERE id=%s", (uid,))[0]["trocar_senha"])
novo, ok = entrar("novo.usuario", INICIAL)
t("primeiro login leva à alteração de senha", ok and novo.get("/").headers.get("Location", "").endswith("/minha-senha"))
livres = {"static", "health", "login", "minha_senha", "logout", "destravar", "membro_entrada", "membro_sair"}
vazou, total = [], 0
for regra in A.app.url_map.iter_rules():
    if regra.endpoint in livres: continue
    url = re.sub(r"<(?:(int):)?[^>]+>", lambda m: "1" if m[1] else "x", regra.rule)
    for metodo in regra.methods - {"HEAD", "OPTIONS"}:
        total += 1
        x = novo.open(url, method=metodo, headers={"X-CSRF-Token": csrf(novo)}, json={} if metodo != "GET" else None)
        if not (x.status_code == 403 or (x.status_code == 302 and x.headers["Location"].endswith("/minha-senha"))):
            vazou.append((metodo, url, x.status_code))
t(f"todas as {total} chamadas internas são bloqueadas (rotas e APIs)", total > 50 and not vazou, vazou[:8])
for nome, args in (("senha atual incorreta", ("errada-999", NOVA)), ("confirmação diferente", (INICIAL, NOVA, "Outra-12345")),
                   ("senha vazia", (INICIAL, "")), ("senha igual à inicial", (INICIAL, INICIAL))):
    t(f"{nome} não conclui a troca", trocar(novo, *args).status_code == 400 and novo.get("/api/meta").status_code == 403)
t("após a troca o sistema é liberado", trocar(novo, INICIAL, NOVA).status_code == 302 and novo.get("/").status_code == 200 and novo.get("/api/meta").status_code == 200)
t("campo trocar_senha volta a falso", not q("SELECT trocar_senha FROM usuarios WHERE id=%s", (uid,))[0]["trocar_senha"])
t("nova senha funciona; a inicial deixa de funcionar", entrar("novo.usuario", NOVA)[1] and not entrar("novo.usuario", INICIAL)[1])
t("auditado, sem as senhas", q("SELECT 1 FROM auditoria WHERE operacao='senha_propria_alterada' AND usuario_id=%s", (uid,))
  and not q("SELECT 1 FROM auditoria a WHERE a::text LIKE %s OR a::text LIKE %s", (f"%{INICIAL}%", f"%{NOVA}%")))
with A.conn() as c:   # conta que já existia antes, sem a marca
    c.execute("INSERT INTO usuarios(nome,login,senha_hash,perfil) VALUES('Antigo','antigo',%s,'admin')", (A.generate_password_hash("Antiga-12345"),))
velho, ok = entrar("antigo", "Antiga-12345")
t("usuário antigo entra normalmente", ok and velho.get("/").status_code == 200)

print("== Nomes na interface ==")
with A.conn() as c:
    c.execute("INSERT INTO auditoria(usuario_nome,perfil,operacao,entidade,registro_id,resultado) VALUES(%s,'admin','membro_identificacao_alterada','lotes_ocorrencias','123456','sucesso')", (NOME,))
# mede cada palavra: se ocupar mais de uma linha foi quebrada; se sair da caixa que a recorta, foi cortada
MEDIR = """el => { const r=[], w=document.createTreeWalker(el, NodeFilter.SHOW_TEXT); let n;
  while(n=w.nextNode()) for(const m of n.data.matchAll(/\\S+/g)){ const g=document.createRange(); g.setStart(n,m.index); g.setEnd(n,m.index+m[0].length);
    const q=[...g.getClientRects()], p=n.parentElement, b=p.getBoundingClientRect(), corta=getComputedStyle(p).overflow!='visible';
    if(q.length!=1 || (corta && q[0].right>b.right+1)) r.push(m[0]); } return r }"""
srv = make_server("127.0.0.1", 0, A.app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
with sync_playwright() as pw:
    nav = pw.chromium.launch()
    for largura in (1440, 1280, 1101, 900, 600, 390, 320):
        pg = nav.new_page(viewport=dict(width=largura, height=800))
        pg.goto(f"http://127.0.0.1:{srv.server_port}/login"); pg.fill("input[name=login]", "novo.usuario"); pg.fill("input[name=senha]", NOVA); pg.press("input[name=senha]", "Enter")
        pg.wait_for_selector("a[data-v=au]", state="attached"); pg.wait_for_timeout(1200)
        if largura <= 1100:
            pg.evaluate("document.querySelector('.side').classList.add('on')"); pg.wait_for_timeout(400)
        menu = pg.eval_on_selector(".userbox .who b", MEDIR); texto = pg.inner_text(".userbox .who b")
        pg.evaluate("document.querySelector('.side').classList.remove('on')")
        pg.evaluate("document.querySelector('a[data-v=au]').click()"); pg.fill("#auu", "Maximiliano"); pg.fill("#auo", "identificacao")
        pg.click("#aub"); pg.wait_for_selector("#aut button[data-aud]"); pg.wait_for_timeout(200)
        grade = pg.eval_on_selector("#aut td[data-label='Usuário']", MEDIR)
        sobra = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
        tabela = pg.evaluate("(t=>t.scrollWidth-t.clientWidth)(document.querySelector('#au .t'))")
        t(f"{largura}px: nome completo, sem palavra cortada no menu e na Auditoria", texto == NOME and not menu and not grade, (menu, grade))
        t(f"{largura}px: sem rolagem horizontal", sobra <= 0 and tabela <= 0, (sobra, tabela))
        pg.close()
    nav.close()
srv.shutdown()
print(f"\n{sum(res)}/{len(res)} testes passaram.")
sys.exit(0 if all(res) else 1)

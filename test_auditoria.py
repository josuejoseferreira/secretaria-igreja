"""Aba Auditoria: consulta sob demanda, no navegador, contra PostgreSQL real (o banco _test é apagado).
    TEST_DATABASE_URL=... python test_auditoria.py     (precisa de: pip install playwright; playwright install chromium)"""
import os, sys, time, threading
URL = os.environ.get("TEST_DATABASE_URL", "")
if not URL.split("?")[0].endswith("_test"): sys.exit("Defina TEST_DATABASE_URL com um banco terminado em _test (ele é zerado).")
SENHA = "Senha-suporte-123"
os.environ.update(DATABASE_URL=URL, DATABASE_URL_DIRECT=URL, SECRET_KEY="chave-de-teste", COOKIE_SECURE="0", SUPORTE_LOGIN="suporte", SUPORTE_PASSWORD=SENHA)
import logging, psycopg, app as A
logging.getLogger("werkzeug").setLevel(logging.ERROR)
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright

res = []
def t(nome, ok, extra=""):
    res.append(bool(ok)); print("OK   " if ok else "FALHA", nome, "" if ok else extra)
def q(sql, p=()):
    with A.conn() as c: return c.execute(sql, p).fetchall()
with psycopg.connect(URL, autocommit=True) as c: c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
A.init_db()
with A.conn() as c:   # registros só neste banco de teste
    c.execute("INSERT INTO auditoria(created_at,usuario_nome,perfil,operacao,entidade,registro_id,resultado,motivo) "
              "SELECT timestamptz '2020-01-10 12:00-03' + g*interval '1 second','Carga','usuario','op_carga','membros',g::text,'sucesso','motivo '||g FROM generate_series(1,120) g")
    c.execute("INSERT INTO auditoria(created_at,usuario_nome,perfil,operacao,resultado) VALUES('2020-03-05 23:30-03','Outra','admin','op_unica','negado')")
historico = q("SELECT * FROM auditoria ORDER BY id")

srv = make_server("127.0.0.1", 0, A.app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
with sync_playwright() as pw:
    nav = pw.chromium.launch(); pg = nav.new_page(); pedidos, erros = [], []
    pg.on("request", lambda r: pedidos.append(r.url) if "/api/auditoria" in r.url or "/api/seguranca" in r.url else None)
    pg.on("pageerror", lambda e: erros.append(str(e)))
    pg.goto(base + "/login"); pg.fill("input[name=login]", "suporte"); pg.fill("input[name=senha]", SENHA); pg.press("input[name=senha]", "Enter")
    pg.wait_for_load_state()
    if "/confirmar-politica" in pg.url: pg.check("input[name=ciente]"); pg.click("button")
    pg.wait_for_selector("a[data-v=au]", state="attached"); pg.wait_for_timeout(1500); pg.evaluate("document.querySelector('a[data-v=au]').click()"); pg.wait_for_timeout(700)
    grade = lambda: pg.inner_text("#aut")
    linhas = lambda: pg.locator("#aut button[data-aud]").count()
    primeiro = lambda: pg.inner_text("#aut tr:first-child td:nth-child(6)")
    def acao(sel):
        pg.click(sel); pg.wait_for_selector("#aub:not([disabled])")
    t("abrir a aba não consulta nada", pedidos == [] and linhas() == 0 and "clique em Consultar" in grade(), pedidos)
    t("filtros visíveis", all(pg.is_visible(s) for s in ("#auo", "#auu", "#aud", "#aua", "#aur", "#aub")))
    pg.fill("#auo", "op_carga"); acao("#aub")
    t("Consultar carrega 50 de 120, mais recente primeiro", linhas() == 50 and "de 120" in pg.inner_text("#aui") and primeiro() == "120")
    t("uma única consulta de registros por clique", sum("/api/auditoria?" in u for u in pedidos) == 1, pedidos)
    with A.conn() as c: c.execute("INSERT INTO auditoria(usuario_nome,operacao,resultado) VALUES('Carga','op_carga','sucesso')")
    pg.fill("#auo", "outra coisa"); acao("#aun")
    t("próxima página mantém os filtros consultados e não desloca com evento novo", "51–100 de 120" in pg.inner_text("#aui") and primeiro() == "70")
    acao("#aun"); t("última página", linhas() == 20 and pg.is_disabled("#aun"))
    acao("#aup"); acao("#aup"); t("voltar até a primeira", "1–50 de 120" in pg.inner_text("#aui") and pg.is_disabled("#aup"))
    pg.click("#aut tr:first-child button"); pg.wait_for_selector("#aut tr:first-child button", state="detached")
    t("detalhes só sob demanda", "motivo 120" in pg.inner_text("#aut tr:first-child"))
    pg.fill("#auo", "op_unica"); acao("#aub")
    t("nova consulta substitui a anterior", linhas() == 1 and "Outra" in grade() and "Carga" not in grade())
    pg.fill("#auo", ""); pg.fill("#auu", "Outra"); pg.select_option("#aur", "negado"); pg.fill("#aud", "2020-03-05"); pg.fill("#aua", "2020-03-05"); acao("#aub")
    t("filtros de usuário, resultado e datas (fuso de São Paulo)", linhas() == 1)
    pg.fill("#auu", "ninguém"); acao("#aub")
    t("sem resultado: mensagem no grid e paginação desligada", "Nenhum registro encontrado." in grade() and pg.is_disabled("#aun") and pg.is_disabled("#aup"))
    t("sem erros de JavaScript", not erros, erros)
    pg.set_viewport_size({"width": 390, "height": 800}); pg.fill("#auu", ""); pg.select_option("#aur", ""); pg.fill("#aud", ""); pg.fill("#aua", ""); acao("#aub")
    t("funciona em largura de celular", linhas() == 50)
    nav.close()
srv.shutdown()

cli = A.app.test_client()
t("sem login não há acesso", cli.get("/api/auditoria").status_code in (401, 302) and cli.get("/api/auditoria/1").status_code in (401, 302))
with A.conn() as c:
    uid = c.execute("INSERT INTO usuarios(nome,login,senha_hash,perfil) VALUES('Comum','comum','x','usuario') RETURNING id").fetchone()["id"]
with cli.session_transaction() as s: s.update(uid=uid, nome="Comum", sv=A._sv("x"), ult=time.time())
t("usuário comum continua sem acesso (403)", cli.get("/api/auditoria").status_code == 403 and cli.get("/api/auditoria/1").status_code == 403)
t("histórico anterior intacto", q("SELECT * FROM auditoria WHERE id <= %s ORDER BY id", (historico[-1]["id"],)) == historico)
print(f"\n{sum(res)}/{len(res)} testes passaram.")
sys.exit(0 if all(res) else 1)

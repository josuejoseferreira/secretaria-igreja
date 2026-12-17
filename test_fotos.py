"""Fotos: guardadas só no PostgreSQL, UMA por membro, sem histórico e sem nenhum armazenamento externo.
Usa SOMENTE TEST_DATABASE_URL (o nome do banco precisa terminar em _test; ele é apagado e recriado). Não usa nenhuma variável R2_*.
    TEST_DATABASE_URL=postgresql://postgres:SENHA@localhost:5432/secretaria_test python test_fotos.py"""
import os, sys, io, re, glob, base64, random

url = os.environ.get("TEST_DATABASE_URL", "")
if not url.split("?")[0].endswith("_test"): sys.exit("TEST_DATABASE_URL deve terminar em _test (o banco é zerado).")
# DATABASE_URL_DIRECT também aponta para o banco de teste: assim o .env local não faz o teste migrar outro banco
os.environ.update(DATABASE_URL=url, DATABASE_URL_DIRECT=url, SECRET_KEY="chave-de-teste", SUPORTE_LOGIN="suporte", SUPORTE_PASSWORD="senha-de-teste-123", HOST="127.0.0.1", COOKIE_SECURE="0")
# O sistema precisa funcionar SEM nenhuma variável R2_*
for k in list(os.environ):
    if k.startswith("R2_"): os.environ.pop(k)
import psycopg
from psycopg.errors import RaiseException
import app as A
from PIL import Image

BASE = os.path.dirname(os.path.abspath(__file__))
res = []
def t(nome, ok, extra=""):
    res.append(bool(ok)); print("OK   " if ok else "FALHA", nome, ("" if ok else extra))

def jpg(seed, tam=(120, 150)):
    """JPEG de ruído (bytes únicos por semente): permite procurar a imagem no banco inteiro."""
    r = random.Random(seed); im = Image.new("RGB", tam)
    im.putdata([(r.randrange(256), r.randrange(256), r.randrange(256)) for _ in range(tam[0] * tam[1])])
    b = io.BytesIO(); im.save(b, "JPEG", quality=95); return b.getvalue()
def durl(b): return "data:image/jpeg;base64," + base64.b64encode(b).decode()
def q(sql, p=()):
    with A.conn() as c: return c.execute(sql, p).fetchall()
def q1(sql, p=()): r = q(sql, p); return r[0] if r else None
def zerar():
    with psycopg.connect(url, autocommit=True) as c: c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")

def copias_da_imagem(b):
    """Em quantas linhas, de QUALQUER tabela, aparece um trecho desta imagem (como bytea em hex ou como texto base64)?"""
    mid = len(b) // 2 // 3 * 3   # trecho do MEIO (o cabeçalho do JPEG é igual em todas as imagens); múltiplo de 3 = base64 alinhado
    hexa = b[mid:mid + 64].hex(); b64 = base64.b64encode(b[mid:mid + 90]).decode()
    n = 0
    for r in q("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'"):
        n += q1(f'SELECT count(*) n FROM "{r["table_name"]}" x WHERE x::text LIKE %s OR x::text LIKE %s', ("%" + hexa + "%", "%" + b64 + "%"))["n"]
    return n

def cpf(n):
    d = [int(x) for x in f"{n:09d}"]
    for p in (9, 10):
        s = sum(v * (p + 1 - i) for i, v in enumerate(d)); d.append((s * 10 % 11) % 10)
    x = "".join(map(str, d)); return f"{x[:3]}.{x[3:6]}.{x[6:9]}-{x[9:]}"

# ---------------------------------------------------------------- 1. nada de R2 no projeto
print("== Sem Cloudflare R2 ==")
t("armazenamento.py não existe mais", not os.path.exists(os.path.join(BASE, "armazenamento.py")))
t("test_r2.py não existe mais", not os.path.exists(os.path.join(BASE, "test_r2.py")))
t("boto3 não é carregado pelo sistema", "boto3" not in sys.modules and "botocore" not in sys.modules)
t("requirements.txt sem boto3", "boto3" not in open(os.path.join(BASE, "requirements.txt")).read().lower())
sobra = []
for f in glob.glob(os.path.join(BASE, "**", "*"), recursive=True):
    if (os.path.isfile(f) and f.endswith((".py", ".example", ".txt", ".html", ".bat", ".sh", ".yml", ".yaml", ".toml")) and ".venv" not in f
            and os.path.basename(f) != "test_fotos.py" and "licencas" not in f):
        txt = open(f, encoding="utf-8", errors="ignore").read()
        if re.search(r"R2_[A-Z_]+|boto3|import armazenamento|cloudflare", txt, re.I): sobra.append(os.path.relpath(f, BASE))
t(".env.example, código e templates sem referência a R2/boto3/Cloudflare", not sobra, sobra)
rotas = {r.rule for r in A.app.url_map.iter_rules()}
t("rotas de versões de foto não existem", not any("versoes" in r for r in rotas))
t("comandos de migração/verificação do R2 não existem", not hasattr(A, "migrar_fotos_cli") and not hasattr(A, "verificar_r2_cli"))

# ---------------------------------------------------------------- 2. migration 026 sobre dados "de produção" simulados
def aplicar_ate_025():
    """Reproduz um banco já em produção: só as migrations 001 a 025 aplicadas."""
    zerar()
    with psycopg.connect(url, autocommit=False) as c:
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(arquivo text PRIMARY KEY)")
        for f in sorted(glob.glob(os.path.join(BASE, "migrations", "*.sql"))):
            n = os.path.basename(f)
            if n < "026": c.execute(open(f, encoding="utf-8").read()); c.execute("INSERT INTO schema_migrations VALUES(%s)", (n,))

def legado():
    """Membro com foto trocada duas vezes (gera 2 versões pelo gatilho antigo), outro com foto removida (1 versão), uma ficha
    aprovada com foto, uma recusada com foto e uma pendente com foto."""
    with psycopg.connect(url) as c:
        m1 = c.execute("INSERT INTO membros(nome,nome_busca,status) VALUES('Maria Teste','maria teste','Ativo') RETURNING id").fetchone()[0]
        m2 = c.execute("INSERT INTO membros(nome,nome_busca,status) VALUES('José Teste','jose teste','Ativo') RETURNING id").fetchone()[0]
        def ins(m, b): c.execute("INSERT INTO membro_foto(membro_id,imagem,tipo,tamanho) VALUES(%s,%s,'image/jpeg',%s) ON CONFLICT(membro_id) DO UPDATE SET imagem=EXCLUDED.imagem,tamanho=EXCLUDED.tamanho", (m, b, len(b)))
        ins(m1, jpg(1)); ins(m1, jpg(2)); ins(m1, jpg(3)); ins(m2, jpg(4)); c.execute("DELETE FROM membro_foto WHERE membro_id=%s", (m2,))
        def ficha(b, sit):
            fid = c.execute("INSERT INTO portal_fichas(tipo,membro_id,dados,foto,foto_tipo,enviada_por_nome) VALUES('atualizacao',%s,'{\"nome\":\"x\"}',%s,'image/jpeg','Maria') RETURNING id", (m1, b)).fetchone()[0]
            if sit == "aprovada": c.execute("UPDATE portal_fichas SET situacao='aprovada',decidida_em=now(),decidida_por_nome='Sec' WHERE id=%s", (fid,))
            if sit == "recusada": c.execute("UPDATE portal_fichas SET situacao='recusada',decidida_em=now(),decidida_por_nome='Sec',justificativa='motivo qualquer' WHERE id=%s", (fid,))
            return fid
        return m1, m2, ficha(jpg(10), "aprovada"), ficha(jpg(11), "recusada"), ficha(jpg(12), "pendente")

print("== Migration 026: banco com dados antigos ==")
aplicar_ate_025(); m1, m2, f_apr, f_rec, f_pen = legado()
t("preparo: o banco antigo tem 3 versões de foto arquivadas", q1("SELECT count(*) n FROM membro_foto_versoes")["n"] == 3)
t("verificar-fotos é só leitura e avisa o que será descartado", A.verificar_fotos_cli() is True)
try: A.init_db(); t("sem confirmação a migration NÃO descarta nada", False)
except RaiseException as e: t("sem confirmação a migration NÃO descarta nada", "Nada foi alterado" in e.diag.message_primary)
t("  ...as 3 versões continuam lá", q1("SELECT count(*) n FROM membro_foto_versoes")["n"] == 3)
t("  ...as imagens das fichas decididas continuam lá", q1("SELECT count(*) n FROM portal_fichas WHERE situacao<>'pendente' AND foto IS NOT NULL")["n"] == 2)
t("  ...026 não ficou registrada como aplicada", q1("SELECT count(*) n FROM schema_migrations WHERE arquivo LIKE '026%%'")["n"] == 0)
atual_antes = bytes(q1("SELECT imagem FROM membro_foto WHERE membro_id=%s", (m1,))["imagem"])
A.init_db(confirmar_descarte_fotos=True)
t("com confirmação a migration é aplicada", q1("SELECT count(*) n FROM schema_migrations WHERE arquivo LIKE '026%%'")["n"] == 1)
t("tabela de versões de fotos removida", q1("SELECT to_regclass('membro_foto_versoes') t")["t"] is None)
t("gatilho e função de arquivamento removidos", q1("SELECT count(*) n FROM pg_trigger WHERE tgname='tg_membro_foto_arquivar'")["n"] == 0 and q1("SELECT count(*) n FROM pg_proc WHERE proname='f_membro_foto_arquivar'")["n"] == 0)
t("foto ATUAL do membro preservada (idêntica)", bytes(q1("SELECT imagem FROM membro_foto WHERE membro_id=%s", (m1,))["imagem"]) == atual_antes)
t("versões antigas sumiram do banco inteiro", all(copias_da_imagem(jpg(s)) == 0 for s in (1, 2, 4)))
t("imagens das fichas aprovada e recusada descartadas", all(copias_da_imagem(jpg(s)) == 0 for s in (10, 11)))
t("texto e decisão das fichas decididas preservados", [r["situacao"] for r in q("SELECT situacao FROM portal_fichas WHERE id IN (%s,%s) ORDER BY id", (f_apr, f_rec))] == ["aprovada", "recusada"]
  and q1("SELECT justificativa j FROM portal_fichas WHERE id=%s", (f_rec,))["j"] == "motivo qualquer")
p = q1("SELECT foto,foto_tipo FROM portal_fichas WHERE id=%s", (f_pen,))
t("foto da ficha PENDENTE preservada", bytes(p["foto"]) == jpg(12) and p["foto_tipo"] == "image/jpeg")
for nome, sql in (("ficha decidida continua sem poder alterar o texto", "UPDATE portal_fichas SET dados='{}' WHERE id=%s"),
                  ("ficha decidida continua sem poder receber foto", "UPDATE portal_fichas SET foto=%s::bytea WHERE id=%s"),
                  ("ficha decidida continua sem poder ser apagada", "DELETE FROM portal_fichas WHERE id=%s")):
    try:
        with A.conn() as c: c.execute(sql, (f_apr,) if "%s::bytea" not in sql else (b"x", f_apr))
        t(nome, False)
    except psycopg.Error: t(nome, True)
t("verificar-fotos depois da migration: nada a descartar", A.verificar_fotos_cli() is True)

print("== Migration 026: impedimentos ==")
aplicar_ate_025()
with psycopg.connect(url) as c:
    mm = c.execute("INSERT INTO membros(nome,nome_busca,status) VALUES('Ref Teste','ref teste','Ativo') RETURNING id").fetchone()[0]
    ref = b"\x00R2:1:" + b"a" * 64 + b":123"
    c.execute("INSERT INTO membro_foto(membro_id,imagem,tipo,tamanho) VALUES(%s,%s,'image/jpeg',123)", (mm, ref))
t("verificar-fotos acusa foto gravada como referência externa", A.verificar_fotos_cli() is False)
try: A.init_db(confirmar_descarte_fotos=True); t("referência externa impede a migration, mesmo com confirmação", False)
except RaiseException: t("referência externa impede a migration, mesmo com confirmação", True)
t("  ...nada foi alterado", q1("SELECT count(*) n FROM schema_migrations WHERE arquivo LIKE '026%%'")["n"] == 0 and q1("SELECT to_regclass('membro_foto_versoes') t")["t"] is not None)

print("== Migration 026: instalação nova (sem nada a descartar) ==")
zerar(); A.init_db()
t("banco novo aplica todas as migrations sem confirmação", q1("SELECT count(*) n FROM schema_migrations")["n"] == len(glob.glob(os.path.join(BASE, "migrations", "*.sql"))))
t("só existe a tabela da foto atual", [r["table_name"] for r in q("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_name LIKE '%%foto%%'")] == ["membro_foto"])

# ---------------------------------------------------------------- 3. o sistema funcionando
def csrf_de(cli):
    with cli.session_transaction() as s: return s.get("csrf", "")
def entrar_admin():
    cli = A.app.test_client(); cli.get("/login")
    r = cli.post("/login", data=dict(login="suporte", senha="senha-de-teste-123", csrf=csrf_de(cli)))
    assert r.status_code in (302, 200), r.status_code
    cli.get("/confirmar-politica")
    cli.post("/confirmar-politica", data=dict(csrf=csrf_de(cli), ciente="sim", versao=A.politica.carregar()[0]))
    cli.get("/"); return cli
def api(cli, metodo, rota, corpo=None):
    h = {"X-CSRF-Token": csrf_de(cli)}
    r = getattr(cli, metodo)(rota, json=corpo, headers=h) if corpo is not None else getattr(cli, metodo)(rota, headers=h)
    return r

adm = entrar_admin()
cong = api(adm, "post", "/api/congregacoes", dict(nome="Sede Teste", codigo="ST", ativo=True))
cong_id = q1("SELECT id FROM congregacoes WHERE nome='Sede Teste'")["id"]

def ficha_membro(nome, n, **extra):
    d = dict(nome=nome, data_nascimento="1990-05-10", sexo="Feminino", estado_civil="Solteiro(a)", cpf=cpf(n), cep="25000-000", uf="RJ",
             logradouro="Rua A", numero="1", complemento="Casa", bairro="Centro", cidade="Cachoeiras", congregacao_id=cong_id, status="Ativo", status_membresia="Membro",
             data_conversao="2005-01-01", data_batismo="2006-01-01", numero_identificacao=str(1000 + n))
    d.update(extra); return d

print("== Cadastro de membro com foto ==")
f1 = jpg(101)
r = api(adm, "post", "/api/membros", ficha_membro("Ana Foto", 111, foto=durl(f1)))
t("cadastro com foto: 201", r.status_code == 201, r.get_data(as_text=True)[:300])
mid = r.get_json()["id"]
t("foto gravada no PostgreSQL, idêntica ao enviado", bytes(q1("SELECT imagem FROM membro_foto WHERE membro_id=%s", (mid,))["imagem"]) == f1)
x = q1("SELECT tipo,tamanho,sha256,(sha256=encode(sha256(imagem),'hex')) ok FROM membro_foto WHERE membro_id=%s", (mid,))
t("tipo, tamanho e SHA-256 do banco corretos", x["tipo"] == "image/jpeg" and x["tamanho"] == len(f1) and x["ok"])
g = adm.get(f"/api/membros/{mid}/foto")
t("rota da foto devolve a imagem (com login)", g.status_code == 200 and g.data == f1 and g.mimetype == "image/jpeg")
t("rota da foto exige login", A.app.test_client().get(f"/api/membros/{mid}/foto").status_code in (401, 302))
t("membro mostra tem_foto", adm.get(f"/api/membros/{mid}").get_json()["tem_foto"] is True)
t("auditoria registra a foto sem guardar a imagem", copias_da_imagem(f1) == 1)   # 1 = só a própria linha de membro_foto

print("== Substituição de foto ==")
f2 = jpg(102)
r = api(adm, "put", f"/api/membros/{mid}", ficha_membro("Ana Foto", 111, foto=durl(f2)))
t("substituição: 200", r.status_code == 200, r.get_data(as_text=True)[:300])
t("continua UMA foto por membro", q1("SELECT count(*) n FROM membro_foto WHERE membro_id=%s", (mid,))["n"] == 1)
t("a foto nova é a atual", adm.get(f"/api/membros/{mid}/foto").data == f2)
t("a foto anterior foi descartada: não existe em NENHUMA tabela", copias_da_imagem(f1) == 0)
txt = " ".join(str(r["x"]) for r in q("SELECT a::text x FROM auditoria a WHERE a.operacao='membro_alterado' ORDER BY id DESC LIMIT 1"))
t("auditoria registra que a foto foi substituída (sem a imagem)", "substituída" in txt and "descartada" in txt)
t("sem 'versões' em lugar nenhum", q1("SELECT to_regclass('membro_foto_versoes') t")["t"] is None)

print("== Carteirinha com foto ==")
with A.conn() as c: cf = A._cart_foto(c, mid)
t("carteirinha usa a foto atual", cf is not None and cf[:3] == b"\xff\xd8\xff")
r = api(adm, "post", "/api/carteirinhas/gerar", dict(ids=[mid]))
t("PDF das carteirinhas gerado", r.status_code == 201, r.get_data(as_text=True)[:300])
pdf_com = bytes(q1("SELECT pdf FROM carteirinha_arquivos ORDER BY id DESC LIMIT 1")["pdf"])
t("é um PDF válido", pdf_com[:5] == b"%PDF-")

print("== Remoção de foto ==")
r = api(adm, "put", f"/api/membros/{mid}", ficha_membro("Ana Foto", 111, foto_remover=True))
t("remoção: 200", r.status_code == 200, r.get_data(as_text=True)[:300])
t("foto removida do banco", q1("SELECT count(*) n FROM membro_foto WHERE membro_id=%s", (mid,))["n"] == 0)
t("rota da foto devolve 404", adm.get(f"/api/membros/{mid}/foto").status_code == 404)
t("a foto removida não existe em NENHUMA tabela", copias_da_imagem(f2) == 0)
txt = " ".join(str(r["x"]) for r in q("SELECT a::text x FROM auditoria a WHERE a.operacao='membro_alterado' ORDER BY id DESC LIMIT 1"))
t("auditoria registra a remoção (sem a imagem)", "removida" in txt)
r = api(adm, "post", "/api/carteirinhas/gerar", dict(ids=[mid]))
t("carteirinha sem foto continua sendo gerada (segunda via)", r.status_code == 201, r.get_data(as_text=True)[:300])
with A.conn() as c: t("carteirinha sem foto: nenhuma foto", A._cart_foto(c, mid) is None)
pdf_sem = bytes(q1("SELECT pdf FROM carteirinha_arquivos ORDER BY id DESC LIMIT 1")["pdf"])
t("o PDF com foto é diferente do PDF sem foto", pdf_com != pdf_sem and len(pdf_com) != len(pdf_sem))
r = api(adm, "put", f"/api/membros/{mid}", ficha_membro("Ana Foto", 111, foto_remover=True))
t("remover de novo quando não há foto não dá erro", r.status_code == 200)
r = api(adm, "put", f"/api/membros/{mid}", ficha_membro("Ana Foto", 111, foto="data:image/jpeg;base64,AAAA"))
t("foto inválida continua sendo recusada", r.status_code == 400)

def form_de(det, n, numid, **extra):
    """Formulário de conferência: o que o membro enviou + o que só a Secretaria informa."""
    d = ficha_membro(det["dados"]["nome"], n); d.update({k: v for k, v in det["dados"].items() if v not in (None, "")}); d["numero_identificacao"] = numid; d.update(extra); return d

# ---------------------------------------------------------------- 4. Portal do Membro
print("== Portal do Membro ==")
api(adm, "put", "/api/config/portal-membro", dict(ativo=True))
def entrar_portal(cpf_txt, novo=False):
    # novo: libera o CPF (envio sem senha); existente: senha individual (vê o próprio cadastro)
    r = api(adm, "post", "/api/config/portal-membro/" + ("liberar" if novo else "senha"), dict(cpf=cpf_txt)); assert r.status_code == 200, r.get_data(as_text=True)
    cli = A.app.test_client(); cli.get("/membro")
    d = dict(cpf=cpf_txt, csrf=csrf_de(cli), acao="enviar" if novo else "alterar")
    if not novo: d["senha"] = r.get_json()["senha"]
    r = cli.post("/membro", data=d, follow_redirects=False); assert r.status_code == 302 and "/portal" in r.headers["Location"], (r.status_code, r.get_data(as_text=True)[:200])
    assert cli.get("/portal").status_code == 200, "Portal do Membro não pode exigir a ciência"
    return cli
def dados_portal(m, **extra):
    d = dict(nome=m["nome"], data_nascimento="1990-05-10", sexo="Feminino", estado_civil="Solteiro(a)", cpf=m["cpf"], cep="25000-000", uf="RJ", logradouro="Rua A",
             numero="1", complemento="Casa", bairro="Centro", cidade="Cachoeiras", congregacao_id=cong_id, data_conversao="2005-01-01", data_batismo="2006-01-01"); d.update(extra); return d

# membro com foto oficial
fo = jpg(201)
r = api(adm, "post", "/api/membros", ficha_membro("Bia Portal", 222, foto=durl(fo)))
bia = r.get_json()["id"]; bia_m = q1("SELECT nome,cpf FROM membros WHERE id=%s", (bia,))
mem = entrar_portal(bia_m["cpf"])
t("membro vê a própria foto oficial no portal", mem.get("/api/portal/foto").data == fo)

# 1) envio de foto nova (ficha pendente)
fa = jpg(202)
r = api(mem, "put", "/api/portal/meu-cadastro", dados_portal(bia_m, foto=durl(fa)))
t("Portal: envio de foto -> ficha pendente", r.status_code == 200 and r.get_json().get("pendente") is True, r.get_data(as_text=True)[:300])
fid_a = q1("SELECT id FROM portal_fichas WHERE membro_id=%s AND situacao='pendente'", (bia,))["id"]
t("a foto pendente fica na ficha, separada da oficial", bytes(q1("SELECT foto FROM portal_fichas WHERE id=%s", (fid_a,))["foto"]) == fa
  and bytes(q1("SELECT imagem FROM membro_foto WHERE membro_id=%s", (bia,))["imagem"]) == fo)
t("a secretaria vê a foto pendente", adm.get(f"/api/portal/fichas/{fid_a}/foto").data == fa)
t("detalhe da ficha informa foto nova", adm.get(f"/api/portal/fichas/{fid_a}").get_json()["foto_nova"] is True)
t("o membro continua vendo a foto OFICIAL enquanto pende", mem.get("/api/portal/foto").data == fo)

# 2) novo envio substitui o pendente: a foto da ficha substituída é descartada
fb = jpg(203)
r = api(mem, "put", "/api/portal/meu-cadastro", dados_portal(bia_m, foto=durl(fb)))
t("novo envio aceito", r.status_code == 200, r.get_data(as_text=True)[:300])
s = q1("SELECT situacao,foto,foto_tipo FROM portal_fichas WHERE id=%s", (fid_a,))
t("ficha anterior ficou 'substituída' e SEM a imagem", s["situacao"] == "substituida" and s["foto"] is None and s["foto_tipo"] is None)
t("a imagem substituída não existe em nenhuma tabela", copias_da_imagem(fa) == 0)
fid_b = q1("SELECT id FROM portal_fichas WHERE membro_id=%s AND situacao='pendente'", (bia,))["id"]
t("a nova ficha pendente mantém a foto", adm.get(f"/api/portal/fichas/{fid_b}/foto").data == fb)
t("foto de ficha decidida deixou de existir (404)", adm.get(f"/api/portal/fichas/{fid_a}/foto").status_code == 404)

# 3) recusa: descarta a imagem e não mexe na foto oficial
r = api(adm, "post", f"/api/portal/fichas/{fid_b}/recusar", dict(justificativa="Foto não identifica a pessoa"))
t("recusa da ficha: 200", r.status_code == 200, r.get_data(as_text=True)[:300])
t("recusada: imagem descartada, decisão e justificativa mantidas", q1("SELECT situacao,foto,justificativa j FROM portal_fichas WHERE id=%s", (fid_b,))["foto"] is None
  and q1("SELECT situacao s FROM portal_fichas WHERE id=%s", (fid_b,))["s"] == "recusada")
t("a imagem recusada não existe em nenhuma tabela", copias_da_imagem(fb) == 0)
t("foto oficial intacta após a recusa", mem.get("/api/portal/foto").data == fo)

# 4) aprovação com foto: a foto da ficha vira a foto atual e a anterior é descartada
fc = jpg(204)
api(mem, "put", "/api/portal/meu-cadastro", dados_portal(bia_m, foto=durl(fc), cidade="Macuco"))
fid_c = q1("SELECT id FROM portal_fichas WHERE membro_id=%s AND situacao='pendente'", (bia,))["id"]
det = adm.get(f"/api/portal/fichas/{fid_c}").get_json()
form = form_de(det, 222, "1222")
r = api(adm, "post", f"/api/portal/fichas/{fid_c}/aprovar", form)
t("aprovação de atualização com foto: 200", r.status_code == 200, r.get_data(as_text=True)[:400])
t("a foto aprovada é a foto atual do membro", bytes(q1("SELECT imagem FROM membro_foto WHERE membro_id=%s", (bia,))["imagem"]) == fc)
t("continua uma foto só", q1("SELECT count(*) n FROM membro_foto WHERE membro_id=%s", (bia,))["n"] == 1)
t("a foto oficial anterior foi descartada de vez", copias_da_imagem(fo) == 0)
s = q1("SELECT situacao,foto FROM portal_fichas WHERE id=%s", (fid_c,))
t("ficha aprovada ficou sem a imagem (a foto já é a oficial); cadastro aplicado", s["situacao"] == "aprovada" and s["foto"] is None and q1("SELECT cidade FROM membros WHERE id=%s", (bia,))["cidade"] == "Macuco")
t("a foto aprovada existe só 1 vez no banco", copias_da_imagem(fc) == 1)
t("o membro vê a foto nova no portal", mem.get("/api/portal/foto").data == fc)
t("histórico cadastral do membro continua (registro da aprovação)", q1("SELECT count(*) n FROM historico_membro WHERE membro_id=%s AND descricao LIKE '%%aprovada%%'", (bia,))["n"] == 1)
t("registro das alterações do membro menciona a foto sem guardar a imagem", "Foto" in str(q1("SELECT campos::text c FROM membro_alteracoes WHERE membro_id=%s ORDER BY id DESC LIMIT 1", (bia,))["c"]) and copias_da_imagem(fc) == 1)

# 5) pedido de remoção de foto pelo Portal
r = api(mem, "put", "/api/portal/meu-cadastro", dados_portal(bia_m, foto_remover=True, cidade="Macuco"))
t("Portal: pedido de remover a foto -> ficha pendente", r.status_code == 200 and r.get_json().get("pendente") is True, r.get_data(as_text=True)[:300])
fid_d = q1("SELECT id FROM portal_fichas WHERE membro_id=%s AND situacao='pendente'", (bia,))["id"]
t("enquanto pende, a foto oficial continua", mem.get("/api/portal/foto").status_code == 200)
det = adm.get(f"/api/portal/fichas/{fid_d}").get_json(); t("detalhe informa o pedido de remoção", det["remover_foto"] is True)
form = form_de(det, 222, "1222")
r = api(adm, "post", f"/api/portal/fichas/{fid_d}/aprovar", form)
t("aprovação do pedido de remoção: 200", r.status_code == 200, r.get_data(as_text=True)[:300])
t("foto oficial removida definitivamente", q1("SELECT count(*) n FROM membro_foto WHERE membro_id=%s", (bia,))["n"] == 0 and copias_da_imagem(fc) == 0)

# 6) novo cadastro pelo portal com foto
novo = A.app.test_client(); novo = entrar_portal(cpf(333), True)
fn = jpg(205)
dn = dados_portal(dict(nome="Carla Nova", cpf=cpf(333)), foto=durl(fn), congregacao_id=cong_id)
r = api(novo, "put", "/api/portal/meu-cadastro", dn)
t("Portal: novo cadastro com foto -> ficha pendente", r.status_code == 200 and r.get_json().get("novo") is True, r.get_data(as_text=True)[:300])
fid_n = q1("SELECT id FROM portal_fichas WHERE tipo='novo_cadastro' AND situacao='pendente'")["id"]
t("foto do novo cadastro fica na ficha pendente (e a secretaria a vê)", adm.get(f"/api/portal/fichas/{fid_n}/foto").data == fn)
det = adm.get(f"/api/portal/fichas/{fid_n}").get_json()
form = form_de(det, 333, "1333")
r = api(adm, "post", f"/api/portal/fichas/{fid_n}/aprovar", form)
t("aprovação de novo cadastro com a foto enviada: 200", r.status_code == 200, r.get_data(as_text=True)[:300])
carla = r.get_json()["membro_id"]
t("novo membro nasce com a foto enviada", bytes(q1("SELECT imagem FROM membro_foto WHERE membro_id=%s", (carla,))["imagem"]) == fn)
t("ficha do novo cadastro ficou sem a imagem", q1("SELECT foto FROM portal_fichas WHERE id=%s", (fid_n,))["foto"] is None and copias_da_imagem(fn) == 1)

# 7) a secretaria troca a foto ao conferir (a foto da ficha é descartada, a da secretaria vale)
api(mem, "put", "/api/portal/meu-cadastro", dados_portal(bia_m, foto=durl(jpg(206)), cidade="Macuco"))
fid_e = q1("SELECT id FROM portal_fichas WHERE membro_id=%s AND situacao='pendente'", (bia,))["id"]
det = adm.get(f"/api/portal/fichas/{fid_e}").get_json(); fsec = jpg(207)
form = form_de(det, 222, "1222", foto=durl(fsec))
r = api(adm, "post", f"/api/portal/fichas/{fid_e}/aprovar", form)
t("secretaria troca a foto na conferência: 200", r.status_code == 200, r.get_data(as_text=True)[:300])
t("vale a foto da secretaria; a do membro foi descartada", bytes(q1("SELECT imagem FROM membro_foto WHERE membro_id=%s", (bia,))["imagem"]) == fsec and copias_da_imagem(jpg(206)) == 0)

# ---------------------------------------------------------------- 5. integridade e demais funções
print("== Integridade e demais funções ==")
t("verificar-integridade funciona sem a tabela de versões", A.verificar_integridade_cli() is True)
t("auditoria geral, congregações e usuários seguem intactos", q1("SELECT count(*) n FROM auditoria")["n"] > 10 and q1("SELECT count(*) n FROM usuarios")["n"] >= 1)
try:
    with A.conn() as c: c.execute("DELETE FROM membros WHERE id=%s", (bia,))
    t("DELETE em membros continua bloqueado", False)
except psycopg.Error: t("DELETE em membros continua bloqueado", True)
t("nenhuma tabela guarda cópia de foto antiga", [r["table_name"] for r in q("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND (table_name LIKE '%%foto%%' OR table_name LIKE '%%versoes%%')")] == ["membro_foto"])

print(f"\nAprovados: {sum(res)} | Reprovados: {len(res) - sum(res)}")
sys.exit(0 if all(res) else 1)

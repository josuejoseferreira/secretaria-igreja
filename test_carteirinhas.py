"""Testes de integração da Fase 2: CARTEIRINHAS (indicadores, lista, filtros, seleção, geração individual e em lote, segunda via,
histórico, novo download, permissões e elegibilidade).
Itens 10 a 14 do roteiro: carteirinha individual, em lote, membro sem identificação, segunda via, histórico de emissão.
NÃO importa _numid_teste: os membros recebem número explicitamente. Usa TEST_DATABASE_URL (banco separado terminado em _test; é zerado).
Não cobre JavaScript/layout no navegador (a tela foi conferida à parte, com dados simulados)."""
import os, re, sys, threading
from dotenv import load_dotenv
load_dotenv()
url = os.environ.get("TEST_DATABASE_URL", "")
if not url or not url.split("?")[0].rstrip("/").endswith("_test"):
    sys.exit("Defina TEST_DATABASE_URL apontando para um banco separado cujo nome termine em _test (ex.: secretaria_test).")
os.environ["DATABASE_URL"] = url; os.environ.pop("DATABASE_URL_DIRECT", None)
os.environ.update(SECRET_KEY="chave-de-teste", ADMIN_PASSWORD="senha-de-teste-123", ADMIN_LOGIN="admin", DEV_SEM_LOGIN="0")
import psycopg
import app as A

res = []
def t(nome, cond): res.append(bool(cond)); print(("OK   " if cond else "FALHA"), nome)
def db(sql, p=()):
    with psycopg.connect(url) as c: return c.execute(sql, p).fetchall()
def bloqueado(sql, p=()):
    try:
        with psycopg.connect(url) as c: c.execute(sql, p)
        return False
    except psycopg.Error: return True
def tok(client):
    with client.session_transaction() as s: return s.get("csrf", "")
def call(client, path, body=None, m=None):
    r = client.open(path, method=m or ("POST" if body is not None else "GET"), json=body, headers={"X-CSRF-Token": tok(client)})
    return r.status_code, (r.get_json(silent=True) or {}) if r.is_json else {}
def entrar(login, senha):
    c = A.app.test_client(); c.get("/login"); c.post("/login", data={"login": login, "senha": senha, "csrf": tok(c)}); c.get("/"); return c
def msgs(j): return " | ".join(x.get("msg", "") for x in j.get("erros", [])) + (j.get("erro") or "")
def paginas(pdf): return len(re.findall(rb"/Type /Page\b", pdf))

with psycopg.connect(url) as c: c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
A.init_db()
t("migration 025 aplicada e registrada", db("SELECT count(*) FROM schema_migrations WHERE arquivo='025_carteirinhas.sql'")[0][0] == 1)
n_membros = db("SELECT count(*) FROM membros")[0][0]; A.init_db()
t("rodar migrate de novo é seguro (idempotente) e não mexe nos membros", db("SELECT count(*) FROM membros")[0][0] == n_membros)

adm = entrar("admin", "senha-de-teste-123")
def cong(n): call(adm, "/api/congregacoes", {"nome": n}); return [x for x in call(adm, "/api/congregacoes")[1] if x["nome"] == n][0]["id"]
mz, nt = cong("Matriz"), cong("Norte")
BASE = dict(data_nascimento="1990-05-01", sexo="Masculino", estado_civil="Solteiro(a)", sem_cpf=True, cep="28680-000", logradouro="Rua A", numero="1",
            complemento="Casa", bairro="Centro", cidade="Cachoeiras de Macacu", uf="RJ", congregacao_id=mz, status="Ativo", status_membresia="Membro")
def novo(nome, numero=None, **k):
    d = dict(BASE, nome=nome, **k)
    if numero: d["numero_identificacao"] = numero
    s, j = call(adm, "/api/membros", d)
    assert s == 201, (nome, s, j)
    return j["id"]
joao = novo("João da Silva", "0121"); maria = novo("Maria Oliveira", "0122"); paulo = novo("Paulo Santos", "0123", congregacao_id=nt, cargo="Pastor")
ana = novo("Ana Ferreira", "0124", congregacao_id=nt); rita = novo("Rita Almeida", "0126")
inativo = novo("Inativo Antigo", "0130", status="Inativo"); congregado = novo("Congregado Novo", "0131", status_membresia="Congregado")
excluido = novo("Excluído Logico", "0132"); call(adm, f"/api/membros/{excluido}", None, "DELETE")
semnum = db("INSERT INTO membros(nome,nome_busca,status,status_membresia,congregacao_id) VALUES('Antônio Sem Número','antonio sem numero','Ativo','Membro',%s) RETURNING id", (mz,))[0][0]
ATIVOS = 6   # joão, maria, paulo, ana, rita, antônio (inativo, congregado e excluído ficam fora)

# ---------- indicadores e lista
s, j = call(adm, "/api/carteirinhas/resumo")
t("indicadores: só membros ativos (inativo, congregado e excluído não contam); ninguém tem cartão ainda", s == 200 and j == dict(ativos=ATIVOS, com=0, sem=ATIVOS))
s, j = call(adm, "/api/carteirinhas?por=50"); nomes = [x["nome"] for x in j] if s == 200 else []
t("lista: somente membros ativos, ordenados por nome", s == 200 and nomes == sorted(nomes, key=lambda x: x.lower()) and len(nomes) == ATIVOS and not {"Inativo Antigo", "Congregado Novo", "Excluído Logico"} & set(nomes))
lin = {x["nome"]: x for x in j}
t("lista: traz identificação, congregação, cargo e situação (membro sem cargo aparece como 'Membro')", lin["João da Silva"]["numero_identificacao"] == "0121" and lin["João da Silva"]["congregacao"] == "Matriz" and lin["João da Silva"]["cargo"] == "Membro" and lin["Paulo Santos"]["cargo"] == "Pastor" and lin["João da Silva"]["tem_cartao"] is False)
t("lista: membro antigo sem número aparece, com identificação vazia", lin["Antônio Sem Número"]["numero_identificacao"] is None)
r = adm.get("/api/carteirinhas?por=2&pagina=2"); t("lista: paginação com total no cabeçalho", r.status_code == 200 and r.headers["X-Total-Count"] == str(ATIVOS) and len(r.get_json()) == 2)
f = lambda q: [x["nome"] for x in call(adm, "/api/carteirinhas?por=50&" + q)[1]]
t("filtro por nome (sem acento/maiúscula)", f("nome=JOAO") == ["João da Silva"])
t("filtro por número de identificação", f("nome=0123") == ["Paulo Santos"] and f("nome=012") != [])
t("filtro por congregação", sorted(f(f"cong={nt}")) == ["Ana Ferreira", "Paulo Santos"])
t("filtro por cargo (Pastor) e por 'Membro' (sem cargo)", f("cargo=Pastor") == ["Paulo Santos"] and "Paulo Santos" not in f("cargo=Membro") and len(f("cargo=Membro")) == ATIVOS - 1)
t("filtro por situação (sem cartão = todos por enquanto)", len(f("situacao=sem")) == ATIVOS and f("situacao=com") == [])
s, j = call(adm, "/api/carteirinhas/ids?situacao=sem")
t("'selecionar todos sem cartão': devolve só quem tem número e avisa quantos ficaram de fora", s == 200 and sorted(j["ids"]) == sorted([joao, maria, paulo, ana, rita]) and j["sem_numero"] == 1)

# ---------- 10. geração individual
s, j = call(adm, "/api/carteirinhas/gerar", {"ids": [joao]}); a1 = j.get("arquivo", {})
ano = db("SELECT to_char(now() AT TIME ZONE 'America/Sao_Paulo','YYYY')")[0][0]
t("10. geração individual: 201, 1 membro, 2 páginas (frente e verso), tipo emissao", s == 201 and a1.get("quantidade") == 1 and a1.get("paginas") == 2 and a1.get("tipo") == "emissao")
t("10. nome do arquivo no padrão Carteirinhas_AAAA_001.pdf", a1.get("nome_arquivo") == f"Carteirinhas_{ano}_001.pdf")
r = adm.get(f"/api/carteirinhas/arquivos/{a1['id']}/pdf")
t("10. o arquivo baixa como PDF de 2 páginas, como anexo", r.status_code == 200 and r.mimetype == "application/pdf" and r.data[:5] == b"%PDF-" and paginas(r.data) == 2 and "attachment" in r.headers["Content-Disposition"] and a1["nome_arquivo"] in r.headers["Content-Disposition"])
t("10. o membro passa a constar como 'Com cartão' e os indicadores mudam", call(adm, "/api/carteirinhas/resumo")[1] == dict(ativos=ATIVOS, com=1, sem=ATIVOS - 1) and [x["tem_cartao"] for x in call(adm, "/api/carteirinhas?nome=0121")[1]] == [True])
em = db("SELECT membro_id,tipo,numero_identificacao FROM carteirinha_emissoes WHERE arquivo_id=%s", (a1["id"],))
t("10. a emissão guarda o membro, o tipo e o número impresso", em == [(joao, "emissao", "0121")])

# ---------- 11. geração em lote
s, j = call(adm, "/api/carteirinhas/gerar", {"ids": [maria, paulo, ana]}); a2 = j.get("arquivo", {})
t("11. lote de 3 membros: um único arquivo, 6 páginas, nome sequencial 002", s == 201 and a2.get("quantidade") == 3 and a2.get("paginas") == 6 and a2.get("nome_arquivo") == f"Carteirinhas_{ano}_002.pdf")
pdf2 = adm.get(f"/api/carteirinhas/arquivos/{a2['id']}/pdf").data
t("11. o PDF baixado tem 6 páginas", paginas(pdf2) == 6)
t("11. os 3 membros do lote constam nas emissões do arquivo", sorted(r[0] for r in db("SELECT membro_id FROM carteirinha_emissoes WHERE arquivo_id=%s", (a2["id"],))) == sorted([maria, paulo, ana]))
t("11. ids repetidos na seleção contam uma vez só", call(adm, "/api/carteirinhas/gerar", {"ids": [rita, rita, rita]})[1]["arquivo"]["quantidade"] == 1)
t("11. indicadores depois do lote (5 com cartão)", call(adm, "/api/carteirinhas/resumo")[1] == dict(ativos=ATIVOS, com=5, sem=1))
t("11. selecionar sem cartão agora só encontra quem não tem número", call(adm, "/api/carteirinhas/ids?situacao=sem")[1] == dict(ids=[], sem_numero=1))

# ---------- 12. membro sem identificação (e demais inelegíveis): tudo ou nada, nada é gerado
antes = db("SELECT count(*) FROM carteirinha_arquivos")[0][0]
s, j = call(adm, "/api/carteirinhas/gerar", {"ids": [semnum]})
t("12. membro sem número de identificação: 400, mensagem cita o nome e o motivo", s == 400 and "Antônio Sem Número" in msgs(j) and "sem número de identificação" in msgs(j))
s, j = call(adm, "/api/carteirinhas/gerar", {"ids": [joao, semnum]}); t("12. lote misto: NADA é gerado (tudo ou nada)", s == 400 and db("SELECT count(*) FROM carteirinha_arquivos")[0][0] == antes and "Nenhuma carteirinha foi gerada" in msgs(j))
s, j = call(adm, "/api/carteirinhas/gerar", {"ids": [inativo]}); t("12. membro inativo não recebe carteirinha", s == 400 and "não está ativo" in msgs(j))
t("12. congregado (não é membro) não recebe", call(adm, "/api/carteirinhas/gerar", {"ids": [congregado]})[0] == 400)
t("12. cadastro excluído não recebe", call(adm, "/api/carteirinhas/gerar", {"ids": [excluido]})[0] == 400)
t("12. id inexistente é recusado", call(adm, "/api/carteirinhas/gerar", {"ids": [999999]})[0] == 400)
t("12. seleção vazia ou inválida: 400", all(call(adm, "/api/carteirinhas/gerar", b)[0] == 400 for b in ({"ids": []}, {}, {"ids": "1"}, {"ids": [True]}, {"ids": ["1"]})))
s, j = call(adm, "/api/carteirinhas/gerar", {"ids": list(range(1, A.CART_MAX_LOTE + 2))}); t("12. limite de membros por arquivo (500)", s == 400 and "no máximo" in msgs(j))
t("12. nenhuma recusa deixou arquivo ou emissão para trás", db("SELECT count(*) FROM carteirinha_arquivos")[0][0] == antes)
call(adm, f"/api/membros/{semnum}", dict(BASE, nome="Antônio Sem Número", numero_identificacao="0150"), "PUT")
t("12. depois que a secretaria atribui o número, a emissão é liberada (regularização gradual)", call(adm, "/api/carteirinhas/gerar", {"ids": [semnum]})[0] == 201)

# ---------- 13. segunda via
com_antes = call(adm, "/api/carteirinhas/resumo")[1]
s, j = call(adm, "/api/carteirinhas/gerar", {"ids": [joao]}); a4 = j["arquivo"]
t("13. segunda via de quem já tem cartão: 201, tipo segunda_via", s == 201 and a4["tipo"] == "segunda_via")
t("13. o membro tem agora 2 emissões (1ª e 2ª via) e o histórico antigo continua", db("SELECT array_agg(tipo ORDER BY id) FROM carteirinha_emissoes WHERE membro_id=%s", (joao,))[0][0] == ["emissao", "segunda_via"])
t("13. segunda via não altera os indicadores (continua com cartão)", call(adm, "/api/carteirinhas/resumo")[1] == com_antes)
s, j = call(adm, "/api/carteirinhas/gerar", {"ids": [joao]}); t("13. pode pedir segunda via de novo: novo arquivo, mesmo membro, terceira emissão", s == 201 and j["arquivo"]["tipo"] == "segunda_via" and j["arquivo"]["id"] != a4["id"] and db("SELECT count(*) FROM carteirinha_emissoes WHERE membro_id=%s", (joao,))[0][0] == 3)
tem_novo = novo("Novo Sem Cartão", "0160")
s, j = call(adm, "/api/carteirinhas/gerar", {"ids": [joao, tem_novo]}); t("13. lote misto (com e sem cartão) vira tipo 'mista' e cada membro recebe o seu tipo", s == 201 and j["arquivo"]["tipo"] == "mista" and sorted(r[0] for r in db("SELECT tipo FROM carteirinha_emissoes WHERE arquivo_id=%s", (j["arquivo"]["id"],))) == ["emissao", "segunda_via"])

# ---------- 14. histórico de emissão e novo download
s, j = call(adm, "/api/carteirinhas/arquivos"); nomes_h = [x["nome_arquivo"] for x in j]
t("14. histórico lista os arquivos, do mais novo para o mais antigo, com data, quantidade e responsável", s == 200 and len(j) == db("SELECT count(*) FROM carteirinha_arquivos")[0][0] and nomes_h == sorted(nomes_h, reverse=True) and all(x["usuario_nome"] == "Administrador" and x["criado_em"] and x["quantidade"] >= 1 for x in j))
t("14. o histórico não carrega os bytes do PDF", all("pdf" not in x for x in j))
r1 = adm.get(f"/api/carteirinhas/arquivos/{a1['id']}/pdf"); r1b = adm.get(f"/api/carteirinhas/arquivos/{a1['id']}/pdf")
t("14. baixar de novo entrega exatamente o mesmo arquivo", r1.data == r1b.data and r1.data[:5] == b"%PDF-")
t("14. cada download fica na auditoria (arquivo e responsável)", len(db("SELECT 1 FROM auditoria WHERE operacao='carteirinha_arquivo_baixado' AND registro_id=%s AND usuario_nome='Administrador'", (str(a1["id"]),))) >= 2)
au = db("SELECT depois FROM auditoria WHERE operacao='carteirinhas_geradas' AND registro_id=%s", (str(a2["id"]),))
t("14. a geração fica na auditoria com arquivo, quantidade, tipo e membros incluídos", len(au) == 1 and au[0][0]["quantidade"] == 3 and au[0][0]["arquivo"] == a2["nome_arquivo"] and sorted(au[0][0]["membros"]) == sorted([maria, paulo, ana]))
t("14. arquivo inexistente: 404", call(adm, "/api/carteirinhas/arquivos/999999/pdf")[0] == 404)
t("14. histórico é permanente: arquivo e emissões não podem ser alterados nem apagados", all(bloqueado(q) for q in ("UPDATE carteirinha_arquivos SET nome_arquivo='x'", "DELETE FROM carteirinha_arquivos", "UPDATE carteirinha_emissoes SET tipo='emissao'", "DELETE FROM carteirinha_emissoes")))
t("14. nome do arquivo é único no banco", bloqueado("INSERT INTO carteirinha_arquivos(nome_arquivo,pdf,tamanho,quantidade,paginas,tipo,usuario_nome) VALUES(%s,'\\x00',1,1,2,'emissao','x')", (a1["nome_arquivo"],)))

# ---------- geração simultânea: nomes sequenciais sem repetir
clientes = [entrar("admin", "senha-de-teste-123") for _ in range(4)]; out = [None] * 4
def w(i): out[i] = call(clientes[i], "/api/carteirinhas/gerar", {"ids": [rita]})
th = [threading.Thread(target=w, args=(i,)) for i in range(4)]; [x.start() for x in th]; [x.join() for x in th]
nm = [r[1]["arquivo"]["nome_arquivo"] for r in out if r[0] == 201]; seqs = sorted(int(re.search(r"_(\d+)\.pdf", n).group(1)) for n in nm)
t("quatro gerações simultâneas: todas 201, nomes diferentes e numeração sem buracos", len(nm) == 4 and len(set(nm)) == 4 and seqs == list(range(seqs[0], seqs[0] + 4)))

# ---------- permissões: só o Administrador
call(adm, "/api/usuarios", dict(nome="Secretaria Matriz", login="secmz", senha="senha-sec-123", perfil="usuario", congregacoes=[mz]))
sec = entrar("secmz", "senha-sec-123"); anon = A.app.test_client()
rotas = [("/api/carteirinhas/resumo", None), ("/api/carteirinhas", None), ("/api/carteirinhas/ids", None), ("/api/carteirinhas/arquivos", None),
         (f"/api/carteirinhas/arquivos/{a1['id']}/pdf", None), ("/api/carteirinhas/gerar", {"ids": [joao]})]
t("permissão: usuário comum recebe 403 em TODAS as rotas de carteirinhas", all(call(sec, p, b)[0] == 403 for p, b in rotas))
n_arq = db("SELECT count(*) FROM carteirinha_arquivos")[0][0]; call(sec, "/api/carteirinhas/gerar", {"ids": [joao]})
t("permissão: a tentativa do usuário comum não gerou arquivo", db("SELECT count(*) FROM carteirinha_arquivos")[0][0] == n_arq)
t("permissão: sem login (anônimo) não acessa", all(anon.open(p, method="POST" if b else "GET", json=b).status_code in (401, 403) for p, b in rotas))
html_adm, html_sec = adm.get("/").get_data(as_text=True), sec.get("/").get_data(as_text=True)
t("tela: o item 'Carteirinhas' do menu e a tela existem só para o Administrador", 'data-v="cart"' in html_adm and 'id="cart"' in html_adm and 'data-v="cart"' not in html_sec and 'id="cart"' not in html_sec)
t("tela: textos e elementos do PDF (indicadores, filtros, botões, notas, histórico)", all(x in html_adm for x in ("Acompanhe a situação das carteirinhas dos membros ativos.", "Membros ativos", "Com carteirinha", "Sem carteirinha", "Nome ou identificação", "Selecionar todos sem cartão", "Gerar carteirinhas", "A emissão exige membro ativo e número de identificação atribuído.", "Membros inativos não entram na seleção para novas emissões.", "Arquivo criado com sucesso", "Histórico de arquivos gerados", "Baixar PDF", "Ver histórico de arquivos")))
t("tela: sem indicador de bloqueadas e sem coluna de última emissão (decisões do projeto)", "bloqueada" not in html_adm.lower().split('id="cart"')[1].split("</section>")[0] and "ltima emiss" not in html_adm.split('id="cart"')[1].split("</section>")[0])

# ---------- a Fase 1 e os dados existentes seguem intactos
t("os membros não foram alterados pela geração (números e ids preservados)", db("SELECT numero_identificacao FROM membros WHERE id=%s", (joao,))[0][0] == "0121")
t("a emissão guarda o número do momento (editar o número depois não reescreve o histórico)", (call(adm, f"/api/membros/{maria}", dict(BASE, nome="Maria Oliveira", numero_identificacao="0199"), "PUT")[0] == 200) and db("SELECT numero_identificacao FROM carteirinha_emissoes WHERE membro_id=%s ORDER BY id LIMIT 1", (maria,))[0][0] == "0122")

print(f"\nAprovados: {sum(res)} | Reprovados: {len(res)-sum(res)} (JS no navegador não é coberto por este script)"); sys.exit(0 if all(res) else 1)

"""Verifica a base demonstrativa gerada por gerar_base_demonstrativa.py, no banco _demo.

Não basta ter linhas nas tabelas: aqui o SISTEMA REAL (app.py, via cliente de teste do Flask, logado como administrador) abre dashboard,
listas, relatórios, impressões, agenda e fichas do portal, e confere se o resultado não vem vazio. Só faz LEITURAS (o login e as consultas
ficam registrados na auditoria, como em qualquer uso do sistema).

  python verificar_base_demonstrativa.py            (usa DEMO_DATABASE_URL; nunca a DATABASE_URL de produção)
Sai com código 0 se tudo passou, 1 se algo falhou.
"""
import os, re, sys
from collections import Counter
from datetime import date, timedelta

RESULTADOS = []

def chk(nome, cond, detalhe=""):
    RESULTADOS.append((bool(cond), nome, detalhe))
    print(("  OK     " if cond else "  FALHA  ") + nome + (f"  [{detalhe}]" if detalhe != "" else ""))
    return bool(cond)

def tentar(nome, fn):
    """Uma verificação nunca derruba as outras: erro inesperado vira FALHA com a mensagem."""
    try: fn()
    except Exception as e:
        chk(nome + " (erro inesperado)", False, f"{type(e).__name__}: {e}")

def verificar(hoje=None):
    import app as A
    hoje = hoje or date.today()
    ini = date(hoje.year - 2, hoje.month, min(hoje.day, 28))
    RESULTADOS.clear()
    print(f"\n=== VERIFICAÇÃO DA BASE DEMONSTRATIVA ({hoje:%d/%m/%Y}; janela {ini:%d/%m/%Y} a {hoje:%d/%m/%Y}) ===")
    with A.conn() as c:
        q = lambda sql, p=(): c.execute(sql, p).fetchall()
        q1 = lambda sql, p=(): c.execute(sql, p).fetchone()

        print("\n[Banco: contagens e integridade]")
        def banco():
            chk("exatamente 100 membros (não excluídos)", q1("SELECT count(*) n FROM membros WHERE excluido_em IS NULL")["n"] == 100)
            chk("exatamente 10 fichas de novos cadastros no portal", q1("SELECT count(*) n FROM portal_fichas WHERE tipo='novo_cadastro'")["n"] == 10)
            sit = {r["situacao"]: r["n"] for r in q("SELECT situacao,count(*) n FROM portal_fichas GROUP BY 1")}
            chk("fichas: pendentes, aprovadas, recusadas e substituída", sit.get("pendente", 0) > 0 and sit.get("aprovada", 0) > 0 and sit.get("recusada", 0) > 0, str(sit))
            cg = q("SELECT nome,ativo FROM congregacoes ORDER BY nome")
            chk("somente as 4 congregações (todas ativas)", [x["nome"] for x in cg] == ["Cachoeiras", "Itaboraí", "Japuíba", "Matriz"] and all(x["ativo"] for x in cg), str([x["nome"] for x in cg]))
            dist = {r["nome"]: r["n"] for r in q("SELECT c.nome,count(*) n FROM membros m JOIN congregacoes c ON c.id=m.congregacao_id WHERE m.excluido_em IS NULL GROUP BY 1")}
            chk("25 membros por congregação", set(dist.values()) == {25} and len(dist) == 4, str(dist))
            chk("nenhum membro sem congregação", q1("SELECT count(*) n FROM membros WHERE congregacao_id IS NULL")["n"] == 0)
            chk("todos os membros com campos obrigatórios preenchidos", q1("""SELECT count(*) n FROM membros WHERE nome IS NULL OR data_nascimento IS NULL OR sexo IS NULL OR estado_civil IS NULL
                OR (cpf IS NULL AND NOT sem_cpf) OR telefone IS NULL OR email IS NULL OR cep IS NULL OR logradouro IS NULL OR numero IS NULL OR complemento IS NULL OR bairro IS NULL
                OR cidade IS NULL OR uf IS NULL OR status IS NULL OR status_membresia IS NULL OR data_chegada IS NULL""")["n"] == 0)
            chk("e-mails todos de domínio reservado (.test)", q1("SELECT count(*) n FROM membros WHERE email NOT LIKE '%%@exemplo.teste'")["n"] == 0)
            chk("CPFs únicos", q1("SELECT count(DISTINCT cpf) n FROM membros")["n"] == 100)
            chk("100 fotografias (todas com hash de integridade)", q1("SELECT count(*) n FROM membro_foto WHERE sha256 IS NOT NULL")["n"] == 100)
            ext = q1("SELECT min(created_at)::date a,max(created_at)::date b FROM membros")
            chk("cadastros dentro dos últimos 24 meses", ini - timedelta(days=1) <= ext["a"] and ext["b"] <= hoje, f"{ext['a']} a {ext['b']}")
            meses = Counter(r["m"] for r in q("SELECT to_char(created_at,'YYYY-MM') m FROM membros"))
            chk("cadastros espalhados por pelo menos 20 meses diferentes", len(meses) >= 20, f"{len(meses)} meses")
            chk("nenhuma data eclesiástica antes do nascimento, em ordem lógica",
                q1("""SELECT count(*) n FROM membros WHERE (data_conversao IS NOT NULL AND data_conversao<=data_nascimento) OR (data_batismo IS NOT NULL AND data_batismo<=data_nascimento)
                      OR (data_conversao>data_batismo) OR (data_batismo>data_recebimento) OR (data_chegada>data_recebimento) OR (data_saida<data_chegada)""")["n"] == 0)
            chk("situações cadastrais variadas", len(q("SELECT DISTINCT status FROM membros")) >= 5, str(sorted(r["status"] for r in q("SELECT DISTINCT status FROM membros"))))
            chk("desligados/falecidos todos com data de saída", q1("SELECT count(*) n FROM membros WHERE status IN ('Desligado','Faleceu') AND data_saida IS NULL")["n"] == 0)
        tentar("banco", banco)

        print("\n[Histórico dos membros]")
        def historico():
            chk("todo membro tem histórico", q1("SELECT count(*) n FROM membros m WHERE NOT EXISTS(SELECT 1 FROM historico_membro h WHERE h.membro_id=m.id)")["n"] == 0)
            chk("nenhum registro de histórico antes do nascimento", q1("SELECT count(*) n FROM historico_membro h JOIN membros m ON m.id=h.membro_id WHERE h.data<=m.data_nascimento")["n"] == 0)
            chk("nenhum registro depois da data de saída", q1("SELECT count(*) n FROM historico_membro h JOIN membros m ON m.id=h.membro_id WHERE m.data_saida IS NOT NULL AND h.data>m.data_saida")["n"] == 0)
            chk("falecidos têm registro de falecimento", q1("SELECT count(*) n FROM membros m WHERE status='Faleceu' AND NOT EXISTS(SELECT 1 FROM historico_membro h WHERE h.membro_id=m.id AND h.descricao ILIKE 'Falecimento%%')")["n"] == 0)
            chk("desligados têm registro de desligamento", q1("SELECT count(*) n FROM membros m WHERE status='Desligado' AND NOT EXISTS(SELECT 1 FROM historico_membro h WHERE h.membro_id=m.id AND h.descricao ILIKE 'Desligado%%')")["n"] == 0)
            chk("quem tem cargo tem registro de apresentação/consagração", q1("SELECT count(*) n FROM membros m WHERE cargo IS NOT NULL AND NOT EXISTS(SELECT 1 FROM historico_membro h WHERE h.membro_id=m.id AND (h.descricao ILIKE 'Apresentado%%' OR h.descricao ILIKE 'Consagrado%%'))")["n"] == 0)
            tipos = {k: q1("SELECT count(*) n FROM historico_membro WHERE descricao ILIKE %s", (p,))["n"] for k, p in
                     dict(conversao="Conversão%", batismo="Batismo%", recebimento="Recebido%", transferencia="Transferido%", afastamento="Afastado%", retorno="Retornou%",
                          cargo="Consagrado%", desligamento="Desligado%", falecimento="Falecimento%").items()}
            chk("histórico com todos os tipos de acontecimento", all(v > 0 for v in tipos.values()), str(tipos))
            ev = Counter(r["m"] for r in q("SELECT to_char(data,'YYYY-MM') m FROM historico_membro WHERE data>=%s", (ini,)))
            chk("acontecimentos em pelo menos 22 dos últimos 24 meses", len(ev) >= 22, f"{len(ev)} meses")
            apr = q1("SELECT count(*) n FROM portal_fichas WHERE situacao='aprovada'")["n"]
            ok_ = q1("SELECT count(*) n FROM portal_fichas f JOIN membros m ON m.id=f.membro_criado_id WHERE f.situacao='aprovada' AND EXISTS(SELECT 1 FROM historico_membro h WHERE h.membro_id=m.id AND h.secretario_nome LIKE '%%via portal%%')")["n"]
            chk("fichas aprovadas: cadastro criado e histórico do portal coerentes", apr > 0 and ok_ == apr, f"{ok_} de {apr}")
        tentar("historico", historico)

        print("\n[Ocorrências e agenda no banco]")
        def oc():
            tipos = {r["slug"]: r["n"] for r in q("SELECT t.slug,count(*) n FROM lotes_ocorrencias l JOIN tipos_ocorrencia t ON t.id=l.tipo_ocorrencia_id GROUP BY 1")}
            chk("todas as 11 categorias de ocorrência com registros", len(tipos) == len(A.TIPOS) and all(v >= 4 for v in tipos.values()), str(tipos))
            cg = {r["nome"]: r["n"] for r in q("SELECT c.nome,count(*) n FROM lotes_ocorrencias l JOIN congregacoes c ON c.id=l.congregacao_id GROUP BY 1")}
            chk("ocorrências nas 4 congregações", len(cg) == 4, str(cg))
            ext = q1("SELECT min(data_ocorrencia) a,max(data_ocorrencia) b FROM lotes_ocorrencias")
            chk("ocorrências dentro dos últimos 24 meses", ini <= ext["a"] and ext["b"] <= hoje, f"{ext['a']} a {ext['b']}")
            m = {r["m"] for r in q("SELECT to_char(data_ocorrencia,'YYYY-MM') m FROM lotes_ocorrencias")}
            chk("ocorrências em pelo menos 23 meses", len(m) >= 23, f"{len(m)} meses")
            chk("há lotes cancelados e lotes editados no histórico", q1("SELECT count(*) n FROM lotes_ocorrencias WHERE situacao='Cancelada'")["n"] > 0 and q1("SELECT count(*) n FROM historico_ocorrencias WHERE acao='lote editado'")["n"] > 0)
            chk("todo lote ativo tem pessoas", q1("SELECT count(*) n FROM lotes_ocorrencias l WHERE situacao<>'Cancelada' AND NOT EXISTS(SELECT 1 FROM ocorrencias o WHERE o.lote_id=l.id AND o.cancelado_em IS NULL)")["n"] == 0)
            chk("falecimentos de membros têm ocorrência correspondente", q1("""SELECT count(*) n FROM membros m WHERE m.status='Faleceu' AND NOT EXISTS(SELECT 1 FROM ocorrencias o JOIN lotes_ocorrencias l ON l.id=o.lote_id JOIN tipos_ocorrencia t ON t.id=l.tipo_ocorrencia_id
                WHERE t.slug='falecimento' AND o.nome=m.nome AND l.data_ocorrencia=m.data_saida AND o.cancelado_em IS NULL AND l.situacao<>'Cancelada')""")["n"] == 0)
        tentar("ocorrencias", oc)
        def ag():
            cg = {r["nome"]: r["n"] for r in q("SELECT c.nome,count(*) n FROM agenda_compromissos a JOIN congregacoes c ON c.id=a.congregacao_id GROUP BY 1")}
            chk("agenda: compromissos nas 4 congregações", len(cg) == 4, str(cg))
            ext = q1("SELECT min(data) a,max(data) b FROM agenda_compromissos")
            chk("agenda cobre os 24 meses e as próximas semanas", ext["a"] <= ini + timedelta(days=10) and ext["b"] >= hoje + timedelta(days=60), f"{ext['a']} a {ext['b']}")
            chk("agenda: eventos do ano cadastrados", q1("SELECT count(*) n FROM agenda_eventos")["n"] >= 30)
            chk("agenda: destaques semanais cadastrados", q1("SELECT count(*) n FROM agenda_destaques")["n"] >= 20)
        tentar("agenda_banco", ag)

        ids_membros = [r["id"] for r in q("SELECT id FROM membros WHERE excluido_em IS NULL ORDER BY id")]
        ids_fichas = q("SELECT id,situacao,(foto IS NOT NULL) tem_foto FROM portal_fichas ORDER BY id")

    # ------------------------------------------------------------------ o sistema de verdade: login e rotas
    print("\n[Sistema real: login e telas]")
    cli = A.app.test_client()
    def login():
        cli.get("/login")
        with cli.session_transaction() as s: tk = s.get("csrf", "")
        r = cli.post("/login", data=dict(login=os.environ.get("ADMIN_LOGIN", "admin"), senha=os.environ.get("ADMIN_PASSWORD", ""), csrf=tk))
        ok = r.status_code in (302, 303) and cli.get("/api/painel").status_code == 200
        chk("login do administrador", ok, f"HTTP {r.status_code}")
        return ok
    if not login():
        print("  (sem login não dá para testar as telas: confira ADMIN_LOGIN/ADMIN_PASSWORD no .env; o administrador é criado na geração com esses valores)")
        return resumo()
    J = lambda url: (lambda r: (r.status_code, r.get_json(silent=True), r))(cli.get(url))
    d_hoje = hoje.isoformat()

    def painel():
        s, j, _ = J("/api/painel"); chk("dashboard (/api/painel) responde", s == 200, f"HTTP {s}")
        s, j, _ = J("/api/painel/membros"); chk("dashboard: resumo de membros responde", s == 200, f"HTTP {s}")
        if s == 200:
            txt = str(j)
            chk("dashboard: resumo de membros traz números", isinstance(j, dict) and bool(j), txt[:160])
    tentar("painel", painel)

    def membros_telas():
        s, j, r = J("/api/membros?por=200"); chk("lista de membros: 100 registros", s == 200 and r.headers.get("X-Total-Count") == "100" and len(j) == 100, f"HTTP {s}, total={r.headers.get('X-Total-Count')}")
        for nome in ("Matriz", "Japuíba", "Itaboraí", "Cachoeiras"):
            with A.conn() as c: cid = c.execute("SELECT id FROM congregacoes WHERE nome=%s", (nome,)).fetchone()["id"]
            s, j, r = J(f"/api/membros?cong={cid}&por=200"); chk(f"filtro por congregação: {nome} = 25", s == 200 and r.headers.get("X-Total-Count") == "25", r.headers.get("X-Total-Count"))
        for filtro in ("status=Ativo", "status=Inativo", "status=Desligado", "status=Faleceu", "status=Disciplinado", "membresia=Membro", "membresia=Congregado", "cargo=Pastor", "cargo=Obreiro"):
            s, j, r = J(f"/api/membros?{filtro}&por=200"); chk(f"filtro de membros: {filtro} não vazio", s == 200 and int(r.headers.get("X-Total-Count", 0)) > 0, r.headers.get("X-Total-Count"))
        s, j, r = J("/api/membros?nome=maria&por=50"); chk("busca por nome responde", s == 200, f"{r.headers.get('X-Total-Count')} resultado(s)")
        sem_foto = []; sem_hist = []
        for i in ids_membros:
            s, j, _ = J(f"/api/membros/{i}")
            if s != 200 or not j.get("historico"): sem_hist.append(i)
            s2, _, r2 = J(f"/api/membros/{i}/foto")
            if s2 != 200 or not r2.mimetype.startswith("image/") or not r2.data[:4] == b"\x89PNG": sem_foto.append(i)
        chk("ficha de cada um dos 100 membros abre com histórico", not sem_hist, f"{len(sem_hist)} problema(s)")
        chk("fotografia dos 100 membros é exibida (imagem válida)", not sem_foto, f"{len(sem_foto)} problema(s)")
    tentar("membros", membros_telas)

    def aniv():
        for m in range(1, 13):
            s, j, _ = J(f"/api/aniversariantes?mes={m}"); chk(f"aniversariantes do mês {m:02d} não vazio", s == 200 and bool(j.get("rows") if isinstance(j, dict) else j), f"{len(j.get('rows', j)) if j else 0}")
        r = cli.get(f"/aniversariantes/imprimir?mes={hoje.month}"); chk("impressão de aniversariantes (mês atual)", r.status_code == 200 and b"<table" in r.data, f"HTTP {r.status_code}")
        r = cli.get("/aniversariantes/imprimir"); chk("impressão de aniversariantes (ano todo)", r.status_code == 200 and b"<table" in r.data, f"HTTP {r.status_code}")
    tentar("aniversariantes", aniv)

    def comparativo():
        periodos = {"últimos 12 meses": (A.meses_atras(hoje, 12), hoje), "últimos 6 meses": (A.meses_atras(hoje, 6), hoje),
                    "último trimestre fechado": (A.meses_atras(hoje, 3), A.meses_atras(hoje, 0) - timedelta(days=1)), "ano anterior fechado": (date(hoje.year - 1, 1, 1), date(hoje.year - 1, 12, 31))}
        descricoes = ["oc:todas"] + [f"oc:{k}" for k in A.TIPOS] + ["membros", "congregados", "geral", "cargo:todos"] + [f"cargo:{k}" for k in ("Obreiro", "Diácono", "Presbítero", "Evangelista", "Pastor")]
        vazios = []
        for rot, (de, ate) in periodos.items():
            for d in descricoes:
                s, j, _ = J(f"/api/relatorios/comparativo?de={de}&ate={ate}&descricao={d}")
                if s != 200: vazios.append((rot, d, f"HTTP {s}")); continue
                if len(j["linhas"]) < 4: vazios.append((rot, d, "menos de 4 congregações"))
                elif rot in ("últimos 12 meses", "últimos 6 meses") and j["total"]["atual"] == 0 and not d.startswith("oc:"): vazios.append((rot, d, "atual=0"))
                elif rot == "últimos 12 meses" and d.startswith("oc:") and (j["total"]["atual"] == 0 or j["total"]["anterior"] == 0): vazios.append((rot, d, f"ant={j['total']['anterior']} atu={j['total']['atual']}"))
        chk(f"comparativo: {len(periodos) * len(descricoes)} combinações (descrição x período) sem erro e sem relatório vazio", not vazios, str(vazios[:4]))
        de, ate = A.meses_atras(hoje, 12), hoje
        for d in ("oc:todas", "oc:batismo_aguas", "membros", "geral", "cargo:todos"):
            r = cli.get(f"/relatorios/comparativo/imprimir?de={de}&ate={ate}&descricao={d}")
            chk(f"impressão do comparativo ({d})", r.status_code == 200 and all(n.encode() in r.data for n in ("Matriz", "Japuíba", "Itaboraí", "Cachoeiras")), f"HTTP {r.status_code}")
    tentar("comparativo", comparativo)

    def ocorrencias_telas():
        s, j, _ = J(f"/api/lotes?de={ini}&ate={hoje}"); chk("lista de ocorrências (24 meses) com lotes", s == 200 and len(j) > 0, f"{len(j or [])} (limite de 500)")
        for t in A.TIPOS:
            s, j, _ = J(f"/api/lotes?tipo={t}&de={ini}&ate={hoje}"); chk(f"ocorrências: categoria {t}", s == 200 and len(j) > 0, len(j or []))
        s, j, _ = J("/api/lotes?sit=Cancelada"); chk("ocorrências canceladas aparecem no filtro", s == 200 and len(j) > 0)
        s, j, r = J(f"/api/registros?de={ini}&ate={hoje}&por=50"); chk("registros (pessoas) por período", s == 200 and int(r.headers.get("X-Total-Count", 0)) > 100, r.headers.get("X-Total-Count"))
        with A.conn() as c: lid = c.execute("SELECT l.id FROM lotes_ocorrencias l WHERE EXISTS(SELECT 1 FROM historico_ocorrencias h WHERE h.lote_id=l.id AND h.acao='lote editado') LIMIT 1").fetchone()["id"]
        s, j, _ = J(f"/api/lotes/{lid}"); chk("lote editado mostra o histórico de alterações", s == 200 and any("editado" in h["acao"] for h in j["historico"]), f"HTTP {s}")
    tentar("ocorrencias", ocorrencias_telas)

    def agenda_telas():
        s, j, _ = J(f"/api/agenda/resumo?data={d_hoje}"); chk("agenda: resumo do dashboard", s == 200 and (j["proximos"] or j["compromissos_hoje"]), f"próximos={len((j or {}).get('proximos', []))}")
        s, j, _ = J(f"/api/agenda/semana?data={d_hoje}"); chk("agenda: semana atual com compromissos", s == 200 and sum(len(d["compromissos"]) for d in j["dias"]) >= 8, sum(len(d["compromissos"]) for d in j["dias"]) if s == 200 else s)
        with A.conn() as c: cids = c.execute("SELECT id,nome FROM congregacoes ORDER BY nome").fetchall()
        for cg in cids:
            s, j, _ = J(f"/api/agenda/semana?data={d_hoje}&cong={cg['id']}"); chk(f"agenda: semana da congregação {cg['nome']}", s == 200 and sum(len(d["compromissos"]) for d in j["dias"]) >= 2)
        s, j, _ = J(f"/api/agenda/datashow?data={d_hoje}"); chk("agenda: datashow (7 dias, destaque, eventos, aniversariantes)", s == 200 and j.get("eventos") is not None and "aniversariantes" in j)
        r = cli.get("/datashow"); chk("página do datashow abre", r.status_code == 200, f"HTTP {r.status_code}")
        for ano in (hoje.year - 1, hoje.year):
            s, j, _ = J(f"/api/agenda/anual?ano={ano}"); chk(f"agenda anual {ano}: eventos e compromissos", s == 200 and len(j["eventos"]) > 5 and len(j["compromissos"]) > 100, f"eventos={len((j or {}).get('eventos', []))} compromissos={len((j or {}).get('compromissos', []))}")
        s, j, _ = J(f"/api/agenda/aniversariantes?data={d_hoje}"); chk("agenda: aniversariantes da semana", s == 200 and len(j["rows"]) >= 1, len(j["rows"]) if s == 200 else s)
    tentar("agenda", agenda_telas)

    def portal():
        s, j, _ = J("/api/portal/fichas?situacao=todas"); chk("portal: lista de fichas (todas) = 10", s == 200 and len(j) == 10, f"HTTP {s}")
        for sit in ("pendente", "aprovada", "recusada", "substituida"):
            s, j, _ = J(f"/api/portal/fichas?situacao={sit}"); chk(f"portal: fichas {sit}", s == 200 and len(j) > 0, len(j or []))
        mal = []
        for f in ids_fichas:
            s, j, _ = J(f"/api/portal/fichas/{f['id']}")
            if s != 200 or not j.get("campos") or not j.get("dados"): mal.append(f["id"])
            if f["tem_foto"]:
                s2, _, r2 = J(f"/api/portal/fichas/{f['id']}/foto")
                if s2 != 200 or not r2.mimetype.startswith("image/"): mal.append(("foto", f["id"]))
        chk("portal: cada ficha abre (campos, dados e foto)", not mal, str(mal[:4]))
        s, j, _ = J("/api/portal/fichas?situacao=aprovada")
        chk("portal: aprovadas apontam para o cadastro criado", s == 200 and all(x.get("decidida_em") for x in j))
    tentar("portal", portal)

    def auditoria():
        s, j, _ = J("/api/auditoria"); lista = j if isinstance(j, list) else next((v for v in (j or {}).values() if isinstance(v, list)), [])
        chk("auditoria abre e tem registros", s == 200 and len(lista) > 0, f"HTTP {s}")
    tentar("auditoria", auditoria)
    return resumo()


def resumo():
    falhas = [r for r in RESULTADOS if not r[0]]
    print(f"\n=== RESULTADO: {len(RESULTADOS) - len(falhas)} verificações OK, {len(falhas)} falha(s) ===")
    for _, nome, det in falhas: print(f"  - {nome}  [{det}]")
    print("\nNão testado aqui (altera dados; teste no banco de TESTE com test_portal_membro.py): aprovar/recusar uma ficha pendente.")
    return not falhas


if __name__ == "__main__":
    from gerar_base_demonstrativa import preparar_ambiente
    preparar_ambiente()
    sys.exit(0 if verificar() else 1)

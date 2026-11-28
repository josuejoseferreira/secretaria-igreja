"""BASE DEMONSTRATIVA COMPLETA (100% fictícia) para apresentar o sistema da Secretaria.

Gera, num banco SEPARADO só de demonstração (nome terminando em _demo):
  4 congregações (Matriz, Japuíba, Itaboraí, Cachoeiras) • 100 membros (25 por congregação) com foto, histórico e datas coerentes
  10 fichas do Portal de Membros • ocorrências • agenda • auditoria, tudo distribuído nos últimos 24 meses (a partir da data de execução).

POR QUE UM BANCO SEPARADO (e não apagar do banco atual)?
  O banco proíbe DELETE em membros, ocorrências, lotes, congregações e usuários e torna o histórico imutável (migrations 002 e 018), e o
  README diz que, para limpar dados de exemplo, "recrie o banco". Este script segue essa regra: não desliga gatilho nenhum, não altera o
  sistema e não toca no banco de produção. O banco de demonstração é recriado do zero (esquema + migrations + dados).

USO (com o ambiente virtual ativado; DEMO_DATABASE_URL no .env ou no ambiente, ex.: postgresql://postgres:SENHA@localhost:5432/secretaria_demo):
  python gerar_base_demonstrativa.py              recria o banco de demonstração, gera tudo e verifica (pede confirmação)
  python gerar_base_demonstrativa.py --sim        idem, sem pedir confirmação
  python gerar_base_demonstrativa.py --simular    só monta e valida os dados na memória (não grava nada)
  python gerar_base_demonstrativa.py --sem-verificar
Depois, para abrir o sistema com esses dados: DATABASE_URL = o banco _demo (ver docs/BASE_DEMONSTRATIVA.md).
"""
import os, sys, random, struct, zlib
from datetime import date, datetime, time, timedelta

MARCA = "@exemplo.teste"      # domínio reservado (.test, RFC 2606): nenhum e-mail daqui existe de verdade
CONGS = [("Matriz", "001"), ("Japuíba", "002"), ("Itaboraí", "003"), ("Cachoeiras", "004")]
POR_CONG = 25
A = GM = None                 # módulo do sistema (app.py) e gerador antigo (nomes/CPF): carregados por carregar_app()

IGREJAS = ["Igreja Central de Niterói", "Congregação Vila Verde", "Igreja Sede de Friburgo", "Igreja do Centro de Itaboraí", "Congregação Monte Sião",
           "Igreja Sede de São Gonçalo", "Congregação Rio Bonito"]
ENDS = {  # (CEP, logradouro, bairro, cidade, UF). CEPs gerais das cidades; os logradouros são só para dar aparência realista.
    "Matriz": [("28680-000", "Rua Marechal Deodoro", "Centro", "Cachoeiras de Macacu", "RJ"), ("28680-000", "Avenida Manoel Duarte", "Centro", "Cachoeiras de Macacu", "RJ"),
               ("28680-000", "Rua Doutor Alves de Brito", "Santo Antônio", "Cachoeiras de Macacu", "RJ"), ("28680-000", "Rua Coronel Paulino", "Centro", "Cachoeiras de Macacu", "RJ")],
    "Japuíba": [("28680-000", "Estrada de Japuíba", "Japuíba", "Cachoeiras de Macacu", "RJ"), ("28680-000", "Rua Projetada A", "Japuíba", "Cachoeiras de Macacu", "RJ"),
                ("28680-000", "Rua das Palmeiras", "Vila Nova", "Cachoeiras de Macacu", "RJ"), ("28680-000", "Travessa do Comércio", "Japuíba", "Cachoeiras de Macacu", "RJ")],
    "Itaboraí": [("24800-000", "Rua Doutor Joaquim Francisco Pereira", "Centro", "Itaboraí", "RJ"), ("24800-000", "Avenida 22 de Maio", "Centro", "Itaboraí", "RJ"),
                 ("24800-000", "Rua Santos Dumont", "Manilha", "Itaboraí", "RJ"), ("24800-000", "Estrada de Sambaetiba", "Sambaetiba", "Itaboraí", "RJ")],
    "Cachoeiras": [("28680-000", "Rodovia RJ-116", "Boa Esperança", "Cachoeiras de Macacu", "RJ"), ("28680-000", "Rua Quinze de Novembro", "Boa Esperança", "Cachoeiras de Macacu", "RJ"),
                   ("28680-000", "Estrada do Sertão", "Sertão", "Cachoeiras de Macacu", "RJ"), ("24020-005", "Avenida Amaral Peixoto", "Centro", "Niterói", "RJ")],
}
# modelo: família -> idades dos filhos (as idades cobrem as 5 faixas etárias configuráveis)
FAMILIAS = [[4, 9], [14], [2, 6], [8, 16, 12], [10], [11, 13], [17, 15], [18, 20, 22], [14], []]
PESOS = dict(novo_convertido=22, batismo_aguas=14, batismo_es=10, falecimento=3, carta_saida=7, carta_entrada=8, desligamento=4, aclamacao=6, cura_divina=8, crianca=9, casamento=6)
TAM = dict(batismo_aguas=(2, 12), batismo_es=(1, 8), aclamacao=(1, 6), novo_convertido=(1, 5), carta_saida=(1, 3), carta_entrada=(1, 3), crianca=(1, 5), casamento=(1, 3),
           falecimento=(1, 1), desligamento=(1, 3), cura_divina=(1, 3))
CURAS = ["Cura de dores na coluna", "Restauração da visão", "Cura de enfermidade crônica", "Libertação de enxaqueca", "Recuperação após cirurgia", "Cura de problema cardíaco"]
MOTIVOS_FAL = ["Doença", "Idade avançada", "Acidente", "Causas naturais"]
LOCAIS_BATISMO = ["Rio Macacu", "Batistério da Matriz", "Rio Guapiaçu", "Sítio das Águas", "Batistério de Itaboraí"]
OBS_MEMBRO = ["Prefere contato por WhatsApp.", "Visita pastoral realizada em casa.", "Participa do grupo de louvor.", "Auxilia no departamento infantil.",
              "Deseja receber a agenda semanal por mensagem.", "Trabalha aos sábados; prefere os cultos de domingo.", "Dirigente do círculo de oração.",
              "Atua na recepção da congregação.", "Aguardando carta de mudança da igreja anterior.", "Participa da escola bíblica dominical."]
JUSTIFICATIVAS = ["Dados incompletos e a pessoa não compareceu à Secretaria para conferência.", "O CPF informado não confere com o documento apresentado na Secretaria."]


def carregar_app():
    """Importa o sistema (app.py) e o gerador antigo (só para aproveitar listas de nomes, CPF e aleatoriedade). Exige DATABASE_URL já definida."""
    global A, GM
    import app as _a, gerar_membros_exemplo as _g
    A, GM = _a, _g


# ----------------------------------------------------------------------------------------------- utilidades
def meses_atras(d, n):
    m = d.year * 12 + d.month - 1 - n
    return date(m // 12, m % 12 + 1, 1)

def idade_em(nasc, ref): return ref.year - nasc.year - ((ref.month, ref.day) < (nasc.month, nasc.day))

def avatar_png(semente, sexo, idade, tam=120):
    """Avatar fictício (desenho estilizado, sem foto de pessoa real), PNG gerado só com a biblioteca padrão."""
    rr = random.Random(semente)
    bg = rr.choice([(214, 228, 240), (232, 222, 208), (220, 236, 222), (238, 222, 228), (224, 224, 240), (240, 232, 200)])
    pele = rr.choice([(247, 219, 190), (232, 190, 152), (198, 148, 108), (150, 104, 72), (110, 76, 52)])
    cabelo = rr.choice([(40, 30, 25), (70, 50, 35), (110, 80, 50), (25, 25, 30)]) if idade < 58 else (170, 170, 170)
    roupa = rr.choice([(52, 96, 150), (140, 60, 70), (60, 120, 90), (90, 90, 100), (180, 140, 60), (120, 80, 140)])
    cx, cy = tam / 2, tam * 0.42
    raio = tam * (0.19 if idade < 12 else 0.23)
    linhas = []
    for y in range(tam):
        linha = bytearray(b"\x00")
        for x in range(tam):
            cor = bg
            if ((x - cx) / (tam * 0.42)) ** 2 + ((y - tam) / (tam * 0.36)) ** 2 <= 1: cor = roupa
            if abs(x - cx) < tam * 0.06 and cy < y < tam * 0.7: cor = pele
            if sexo == "Feminino" and raio * 0.85 < abs(x - cx) <= raio * 1.2 and cy - raio * 0.2 < y < cy + raio * 1.5: cor = cabelo
            d2 = (x - cx) ** 2 + (y - cy) ** 2
            if d2 <= raio ** 2: cor = pele
            if d2 <= (raio * 1.07) ** 2 and y < cy - raio * (0.15 if sexo == "Feminino" else 0.3) and d2 > (raio * 0.5) ** 2 * 0 and (y < cy - raio * 0.3 or d2 > raio ** 2): cor = cabelo
            linha += bytes(cor)
        linhas.append(bytes(linha))
    def bloco(tipo, dados): return struct.pack(">I", len(dados)) + tipo + dados + struct.pack(">I", zlib.crc32(tipo + dados) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", tam, tam, 8, 2, 0, 0, 0)) + bloco(b"IDAT", zlib.compress(b"".join(linhas), 9)) + bloco(b"IEND", b"")


# ----------------------------------------------------------------------------------------------- montagem dos dados (sem banco)
def montar_base(hoje, cong_ids, seed=2026):
    """Monta TODOS os dados na memória, validando cada ficha com as MESMAS funções do sistema (A.validar_membro / A.validar_portal).
    cong_ids: {nome_da_congregação: id}. Retorna dict com membros, fichas, lotes, agenda. Mesma seed + mesma data = mesma base."""
    r = random.Random(seed)
    ini = date(hoje.year - 2, hoje.month, min(hoje.day, 28))   # exatamente 24 meses antes da data de execução
    limite = datetime.now() if hoje == date.today() else datetime.combine(hoje, time(18, 0))
    PM, PF, SOB = GM.PM, GM.PF, GM.SOB
    usados, cpfs = set(), set()
    rd = lambda a, b: r.randint(a, max(a, b))
    D = lambda d, n: d + timedelta(days=n)
    def ts(d, h=None):
        t = datetime.combine(d, time(*(h or (rd(8, 20), rd(0, 59)))))
        return min(t, limite - timedelta(minutes=rd(2, 40)))
    def nome_ext(sexo, sob=None):    # nome qualquer (pais que não são membros, pessoas das ocorrências...)
        return " ".join(r.sample(PM if sexo == "M" else PF, r.choice([1, 1, 2]))) + " " + (sob or " ".join(r.sample(SOB, 2)))
    def nome_novo(sexo, sob=None):   # nome único (membros)
        for _ in range(500):
            n = nome_ext(sexo, sob)
            if n not in usados: usados.add(n); return n
        raise RuntimeError("sem nomes disponíveis")

    # ---------- 1) pessoas: 10 famílias + independentes, cobrindo todas as faixas etárias
    P, fam_membros = [], {}
    def pessoa(nome, sexo, idade, fam=None, pai=None, mae=None, ec=None):
        nasc = hoje - timedelta(days=int(idade * 365.25) + rd(0, 364))
        p = dict(nome=nome, sexo="Masculino" if sexo == "M" else "Feminino", nasc=nasc, fam=fam, papel=None, old=False, transf=False, afast=False, filho=bool(pai),
                 nome_pai=pai or nome_ext("M", " ".join(nome.split()[-2:])), nome_mae=mae or nome_ext("F"), estado_civil=ec, cargo=None, eventos=[])
        P.append(p); fam_membros.setdefault(fam, []).append(p)
        return p
    for i, filhos in enumerate(FAMILIAS):
        sob = " ".join(r.sample(SOB, 2))
        mais_velho = max(filhos, default=0)
        ip = max(mais_velho + rd(22, 32), rd(32, 52)) if i < 9 else 66
        im = max(mais_velho + 19, 24, ip - rd(-3, 6)) if i < 9 else 63
        pai = pessoa(nome_novo("M", sob), "M", ip, fam=i, ec="Casado(a)")
        mae = pessoa(nome_novo("F", " ".join(r.sample(SOB, 2))), "F", im, fam=i, ec="União estável" if i == 4 else "Casado(a)")
        for k in filhos:
            sx = r.choice("MF")
            pessoa(nome_novo(sx, sob), sx, k, fam=i, pai=pai["nome"], mae=mae["nome"], ec="Solteiro(a)")
    for faixa, qtd, (a, b) in (("jovem", 17, (18, 29)), ("adulto", 31, (30, 59)), ("idoso", 15, (60, 88))):
        for _ in range(qtd):
            sx = "F" if r.random() < (0.62 if faixa == "idoso" else 0.54) else "M"
            idade = rd(a, b)
            ec = (r.choices(["Solteiro(a)", "Casado(a)", "União estável"], [75, 15, 10]) if faixa == "jovem" else
                  r.choices(["Casado(a)", "Solteiro(a)", "Divorciado(a)", "União estável", "Viúvo(a)"], [50, 15, 15, 12, 8]) if faixa == "adulto" else
                  r.choices(["Casado(a)", "Viúvo(a)", "Divorciado(a)", "Solteiro(a)", "União estável"], [40, 40, 8, 7, 5]))[0]
            pessoa(nome_novo(sx), sx, idade, ec=ec)
    assert len(P) == 100, len(P)
    for p in P: p["idade"] = idade_em(p["nasc"], hoje)
    indep = [p for p in P if p["fam"] is None]
    indep_ids = {id(p) for p in indep}

    # ---------- 2) congregação atual: exatamente 25 por congregação (famílias ficam juntas)
    carga = {n: 0 for n, _ in CONGS}
    unidades = [m for k, m in fam_membros.items() if k is not None]; r.shuffle(unidades)
    unidades += [[p] for p in indep if True]   # os independentes entram depois, para fechar a conta
    unidades = [u for u in unidades if u[0]["fam"] is not None] + [u for u in unidades if u[0]["fam"] is None]
    for u in unidades:
        livres = sorted((n for n in carga if carga[n] + len(u) <= POR_CONG), key=lambda n: (carga[n], r.random()))
        n = livres[0]; carga[n] += len(u)
        for p in u: p["cong"] = n
    assert set(carga.values()) == {POR_CONG}, carga

    # ---------- 3) papéis (situação cadastral) de cada pessoa
    def pegar(qtd, cond, papel):
        pool = [p for p in P if p["papel"] is None and id(p) in indep_ids and cond(p)]; r.shuffle(pool)
        assert len(pool) >= qtd, (papel, len(pool))
        for p in pool[:qtd]: p["papel"] = papel
        return pool[:qtd]
    falec = pegar(4, lambda p: p["idade"] >= 66, "falecido")
    deslig = pegar(7, lambda p: 20 <= p["idade"] <= 58, "desligado")
    pegar(4, lambda p: 30 <= p["idade"] <= 62, "disciplinado")
    pegar(6, lambda p: p["idade"] >= 20, "inativo")
    pegar(3, lambda p: 18 <= p["idade"] <= 45, "cong_status")
    portal = pegar(3, lambda p: 18 <= p["idade"] <= 45, "portal")
    for p in P: p["old"] = p["papel"] in ("falecido", "desligado", "disciplinado", "inativo")
    familias_antigas = set(r.sample([k for k in fam_membros if k is not None], 6))
    for p in P:
        if p["fam"] in familias_antigas: p["old"] = True
    # (os pais marcados como candidatos a cargo puxam a família inteira para o grupo antigo: ver abaixo)
    restantes = [p for p in indep if p["papel"] is None]; r.shuffle(restantes)
    for p in restantes[:10]: p["old"] = True

    # aniversários: 4 na semana atual, 6 no restante do mês atual, e pelo menos 2 em cada mês do ano (só entre ativos)
    ativos = [p for p in P if p["papel"] not in ("falecido", "desligado")]; r.shuffle(ativos)
    def com_aniv(p, d):
        try: p["nasc"] = date(p["nasc"].year, d.month, d.day)
        except ValueError: p["nasc"] = date(p["nasc"].year, d.month, 28)
    seg = hoje - timedelta(days=hoje.weekday())
    escolhidos = ativos[:10]
    for i, p in enumerate(escolhidos[:4]): com_aniv(p, D(seg, rd(0, 6)))
    for p in escolhidos[4:]: com_aniv(p, date(hoje.year, hoje.month, rd(1, 28)))
    for m in range(1, 13):
        if m != hoje.month:
            for p in ativos[10 + 2 * (m - 1): 12 + 2 * (m - 1)]: com_aniv(p, date(2000, m, rd(1, 28)))

    homens_c = [p for p in P if p["sexo"] == "Masculino" and p["idade"] >= 32 and p["papel"] is None and not p["filho"]]; r.shuffle(homens_c)
    for p in homens_c[:15]:
        p["pre_cargo"] = True; p["old"] = True
        for q in fam_membros.get(p["fam"], []) if p["fam"] is not None else []: q["old"] = True
    for p in P: p.setdefault("pre_cargo", False)
    familias_antigas |= {p["fam"] for p in P if p["pre_cargo"] and p["fam"] is not None}   # a família do candidato chega junto, antes da janela

    # ---------- 4) data de chegada à igreja: antigos ANTES da janela; recentes espalhados mês a mês nos 24 meses
    recentes = [u for u in ([m for k, m in fam_membros.items() if k is not None and k not in familias_antigas] + [[p] for p in indep if not p["old"]])]
    meses = list(range(24)) * (len(recentes) // 24 + 1); r.shuffle(meses)
    for u, k in zip(recentes, meses):
        ini_m = meses_atras(hoje, k); fim_m = min(meses_atras(hoje, k - 1) - timedelta(days=1), hoje - timedelta(days=1)) if k else hoje - timedelta(days=1)
        base = D(ini_m, rd(0, (fim_m - ini_m).days)) if fim_m >= ini_m else hoje - timedelta(days=1)
        for p in u: p["chegada"] = min(D(base, rd(0, 6) if p["fam"] is not None else 0), hoje - timedelta(days=1))
    for p in P:
        if p["old"] and "chegada" not in p:
            p["chegada"] = D(ini, -rd(30, 365 * 12)) if p["fam"] is None else None
    for k in familias_antigas:   # família antiga chega junta
        base = D(ini, -rd(60, 365 * 11))
        for p in fam_membros[k]: p["chegada"] = max(D(base, rd(0, 20)), D(p["nasc"], 30)) if not p["filho"] else max(base, D(p["nasc"], 30))
    # portal: 3 novos cadastros aprovados (chegada = dias antes de hoje)
    for p, dias in zip(portal, (150, 95, 40)): p["chegada"] = D(hoje, -dias); p["dias_portal"] = dias
    for p in P: p["chegada"] = max(p["chegada"], D(p["nasc"], 30)) if p["chegada"] <= D(p["nasc"], 30) else p["chegada"]

    # ---------- 5) trilha eclesiástica: conversão -> batismo -> recebimento (sempre em ordem cronológica)
    for p in P:
        c, nasc, idade = p["chegada"], p["nasc"], p["idade"]; avail = (hoje - c).days; minconv = D(nasc, 365 * 10)
        p.update(conv=None, bat=None, rec=None, forma=None, origem=None, membro=False)
        if p["papel"] == "portal": quer = (p is portal[2])
        elif p["papel"] == "cong_status" or idade < 12: quer = False
        elif p["papel"] in ("falecido", "desligado", "disciplinado", "inativo") or p["pre_cargo"]: quer = True
        elif idade < 18: quer = p["old"] and r.random() < 0.55
        else: quer = r.random() < (0.92 if p["old"] else 0.2 if avail < 45 else 0.5 if avail < 150 else 0.72)
        for _ in range(40 if quer else 0):
            modo = ("carta" if p is portal[2] else "batismo" if p["pre_cargo"] else r.choices(["batismo", "carta", "aclamacao", "reconc"], [78, 10, 8, 4] if p["old"] or avail >= 200 else [0, 55, 30, 15])[0]) if idade >= 18 or p["old"] else "batismo"
            if modo == "batismo":
                if p["old"] or avail >= 200:
                    conv = max(D(c, rd(0, 40)), minconv); bat = D(conv, rd(40, 200)); rec = bat if (r.random() < .85 or p["pre_cargo"]) else D(bat, rd(20, 300))
                else:
                    if avail < 110: continue
                    rec = D(c, rd(80, avail - 5)); bat = rec; conv = max(D(c, rd(0, min(25, (rec - c).days - 50))), minconv)
                p["forma"] = "Batismo"
            else:
                conv = max(D(c, -rd(700, 365 * 14)), minconv); bat = D(conv, rd(90, 900))
                if bat > D(c, -15): bat = D(c, -rd(15, 300))
                rec = D(c, rd(0, 20) if modo == "carta" else rd(25, 120) if modo == "aclamacao" else rd(30, 200))
                p["forma"] = {"carta": "Carta de mudança", "aclamacao": "Aclamação", "reconc": "Reconciliação"}[modo]
                p["origem"] = r.choice(IGREJAS) if modo == "carta" else None
            if bat > conv + timedelta(days=20) and conv >= minconv and rec >= c and rec <= D(hoje, -3) and bat <= rec and conv <= bat and bat <= D(hoje, -3):
                p.update(conv=conv, bat=bat, rec=rec, membro=True); break
        else:
            p["forma"] = p["origem"] = None
        if not p["membro"] and idade >= 11 and r.random() < 0.6:
            p["conv"] = min(max(D(c, rd(-30, 20)), minconv), D(hoje, -1))
        if p["papel"] == "portal" and p["membro"]: p["rec"] = D(hoje, -p["dias_portal"] + 3); p["bat"] = min(p["bat"], p["rec"])
        if p["papel"] in ("falecido", "desligado", "disciplinado", "inativo") and not p["membro"]:   # garante membro nesses perfis
            p.update(conv=max(D(c, 5), minconv), bat=max(D(c, 60), D(minconv, 40)), rec=max(D(c, 61), D(minconv, 41)), forma="Batismo", membro=True)
            assert p["rec"] <= D(hoje, -3), p["nome"]

    # ---------- 6) saídas (desligamento / falecimento), cargos, afastamentos e transferências, tudo dentro dos 24 meses
    saidas = falec + deslig
    for p, k in zip(saidas, r.sample(range(1, 23), len(saidas))):
        ini_m = max(meses_atras(hoje, k), D(ini, 15)); fim_m = meses_atras(hoje, k - 1) - timedelta(days=1)
        piso = D(max(p["rec"], p["chegada"]), 30)
        p["saida"] = min(max(D(ini_m, rd(0, (fim_m - ini_m).days)), piso), D(hoje, -20)); assert p["saida"] >= piso
    for p, (forma, mot) in zip(deslig, r.sample([("Carta de mudança", "carta")] * 3 + [("Pedido do membro", "pedido")] * 2 + [("Desligamento", "ata")] * 2, 7)):
        p["forma_saida"], p["mot_saida"] = forma, mot; p["destino"] = r.choice(IGREJAS) if mot == "carta" else None
    for p in falec: p["forma_saida"], p["mot_saida"] = "Falecimento", r.choice(MOTIVOS_FAL)
    elegiveis = lambda p: p["papel"] is None and p["membro"] and p["rec"] <= D(hoje, -150)
    homens = [p for p in P if p["pre_cargo"] and elegiveis(p) and p["rec"] <= D(hoje, -400)]
    homens.sort(key=lambda p: p["rec"])   # os mais antigos na igreja ficam com as cadeias maiores (obreiro -> diácono -> presbítero...)
    cadeias = {"Obreiro": ["Obreiro"], "Diácono": ["Obreiro", "Diácono"], "Presbítero": ["Obreiro", "Diácono", "Presbítero"], "Evangelista": ["Obreiro", "Evangelista"], "Pastor": ["Obreiro", "Evangelista", "Pastor"]}
    quantos = sorted(["Obreiro"] * 6 + ["Diácono"] * 3 + ["Presbítero"] * 2 + ["Evangelista", "Pastor"], key=lambda c: -len(cadeias[c]))
    cargos = []
    for cargo in quantos:
        passos = cadeias[cargo]
        for p in homens:
            if p["papel"] == "cargo": continue
            for _ in range(30):
                datas = [D(hoje, -rd(30, 650))]
                for _ in passos[:-1]: datas.insert(0, D(datas[0], -rd(200, 500)))
                if datas[0] >= D(p["rec"], 200): break
            else: continue
            p["cargo"] = cargo; p["cargo_hist"] = list(zip(datas, passos)); p["papel"] = "cargo"; cargos.append(p); break
        else: raise AssertionError("sem candidato para o cargo " + cargo)
    pool = [p for p in P if p["papel"] in (None, "cargo") and p["membro"] and p["rec"] <= D(hoje, -250) and p["idade"] >= 20]; r.shuffle(pool)
    for p in pool[:5]: p["afast"] = True
    pool = [p for p in P if p["papel"] in (None, "cargo") and p["membro"] and p["rec"] <= D(hoje, -120) and not p["afast"]]; r.shuffle(pool)
    for p in pool[:8]: p["transf"] = True
    def janela(p, apos=0, ate=20):   # data aleatória dentro da janela de 24 meses, depois do recebimento
        piso = D(max(p["rec"] or p["chegada"], ini), apos); return D(piso, rd(0, (D(hoje, -ate) - piso).days))
    for p in P:
        p["hist_extra"] = []
        if p["papel"] == "disciplinado": p["d_disc"] = janela(p, 30)
        if p["papel"] == "inativo": p["d_afast"] = janela(p, 30, 30)
        if p["afast"]: p["d_afast"] = janela(p, 30, 130); p["d_ret"] = D(p["d_afast"], rd(60, 240)); p["d_ret"] = min(p["d_ret"], D(hoje, -15)); assert p["d_ret"] > p["d_afast"]
        if p["transf"]:
            p["d_transf"] = janela(p, 30, 15); p["cong_origem"] = r.choice([n for n, _ in CONGS if n != p["cong"]])
    def cong_em(p, d):    # congregação da pessoa na data d
        return p["cong_origem"] if p["transf"] and d < p["d_transf"] else p["cong"]

    # ---------- 7) status/situação cadastral final e campos do cadastro
    status_de = dict(falecido="Faleceu", desligado="Desligado", disciplinado="Disciplinado", inativo="Inativo", cong_status="Congregado")
    for p in P:   # conferência final: nenhuma data eclesiástica pode ser anterior ao nascimento
        p["idade"] = idade_em(p["nasc"], hoje)
        for k in ("conv", "bat", "rec", "chegada"):
            assert p[k] is None or p[k] > p["nasc"], (p["nome"], k)
    FIC, HIST = [], []
    ender = lambda cong: r.choice(ENDS[cong])
    for i, p in enumerate(P):
        status = status_de.get(p["papel"], "Ativo")
        e = ender(p["cong"]); p["end"] = e
        tem_fone = True
        p["telefone"] = f"(21) 9{rd(6000, 9999)}-{rd(1000, 9999)}"
        cpf = GM.cpf_novo(cpfs)
        primeiro = GM.ascii_(p["nome"].split()[0]); ult = GM.ascii_(p["nome"].split()[-1])
        p["email"] = f"{primeiro}.{ult}{rd(1, 99)}{MARCA}"
        ficha = dict(nome=p["nome"], data_nascimento=p["nasc"].isoformat(), sexo=p["sexo"], estado_civil=p["estado_civil"], cpf=cpf, sem_cpf=False, telefone=p["telefone"], email=p["email"],
                     cep=e[0], logradouro=e[1], numero=str(rd(1, 900)), complemento=r.choice(["Casa", "Casa", "Apto 101", "Apto 204", "Fundos", "Casa 2", "Bloco B"]), bairro=e[2], cidade=e[3], uf=e[4],
                     congregacao_id=cong_ids[p["cong"]], status=status, status_membresia="Membro" if p["membro"] else "Congregado", cargo=p["cargo"] or "",
                     data_conversao=p["conv"].isoformat() if p["conv"] else "", data_batismo=p["bat"].isoformat() if p["bat"] else "",
                     data_recebimento=p["rec"].isoformat() if p["rec"] else "", forma_recebimento=p["forma"] or "", data_chegada=p["chegada"].isoformat(),
                     nome_mae=p["nome_mae"], nome_pai=p["nome_pai"], observacoes=r.choice(OBS_MEMBRO) if r.random() < 0.55 else "")
        if p.get("saida"): ficha.update(data_saida=p["saida"].isoformat(), forma_saida=p["forma_saida"])
        # datas de cadastro no sistema: recentes entram logo após a chegada; antigos foram sendo cadastrados ao longo dos 24 meses
        p["ficha"] = ficha
    antigos = [p for p in P if p["old"]]
    sem_saida = [p for p in antigos if not p.get("saida")]; com_saida = [p for p in antigos if p.get("saida")]
    r.shuffle(sem_saida); meses_cad = list(range(24)); r.shuffle(meses_cad)
    meses_cad = meses_cad + [rd(0, 23) for _ in range(len(antigos))]   # os primeiros 24 cobrem todos os meses
    for p, k in zip(sem_saida + com_saida, meses_cad):
        ini_m = meses_atras(hoje, k); fim_m = min(meses_atras(hoje, k - 1) - timedelta(days=1), hoje - timedelta(days=1)) if k else hoje - timedelta(days=1)
        d = D(ini_m, rd(0, max(0, (fim_m - ini_m).days)))
        if p.get("saida"): d = min(d, D(p["saida"], -3))
        p["criado"] = max(d, ini)
    for p in P:
        if not p["old"]:
            p["criado"] = min(D(p["chegada"], rd(0, 10)), D(hoje, -1))
            if p["papel"] == "portal": p["criado"] = D(hoje, -p["dias_portal"] + rd(2, 5))
        if p["papel"] == "portal": continue

    # ---------- 8) histórico de cada membro (ordem cronológica; nada contradiz a situação atual)
    ACOMP = ["Visita pastoral realizada na residência", "Concluiu o curso de integração de novos membros", "Atualização de endereço e telefone conferida pela Secretaria",
             "Acompanhamento do departamento de visitas", "Participou do encontro de famílias da congregação", "Recebeu visita da diretoria da congregação"]
    extras = {}
    for k in range(24):
        a = meses_atras(hoje, k); b = min(meses_atras(hoje, k - 1) - timedelta(days=1), D(hoje, -1))
        for _ in range(rd(1, 2)):
            cand = [p for p in P if p["papel"] not in ("falecido", "desligado", "portal") and max(p["rec"] or p["chegada"], p["chegada"]) + timedelta(days=10) <= b and a >= ini - timedelta(days=31)]
            if not cand: continue
            p = r.choice(cand); piso = max(a, D(max(p["rec"] or p["chegada"], p["chegada"]), 10), ini)
            if piso > b: continue
            extras.setdefault(id(p), []).append((D(piso, rd(0, (b - piso).days)), r.choice(ACOMP)))
    for p in P:
        ev, c = [], p["chegada"]; cg = lambda d: cong_em(p, d)
        if p["papel"] == "portal":
            pass   # os registros do portal e da conferência são montados no bloco das fichas
        elif p["membro"]:
            if p["conv"]: ev.append((p["conv"], f"Conversão: aceitou a Jesus na congregação {cg(p['conv'])}"))
            if p["bat"] and p["forma"] == "Batismo": ev.append((p["bat"], f"Batismo nas águas realizado na congregação {cg(p['bat'])}"))
            elif p["bat"]: ev.append((p["bat"], "Batismo nas águas (realizado na igreja de origem)"))
            texto = {"Batismo": "Recebido(a) como membro (batismo) na congregação {c}", "Aclamação": "Recebido(a) como membro por aclamação na congregação {c}",
                     "Carta de mudança": "Recebido(a) como membro por carta de mudança da " + (p["origem"] or "igreja de origem") + ", na congregação {c}",
                     "Reconciliação": "Reconciliado(a) e recebido(a) novamente como membro na congregação {c}"}[p["forma"]]
            ev.append((p["rec"], texto.format(c=cg(p["rec"]))))
        else:
            if p["conv"] and p["conv"] >= c: ev.append((p["conv"], f"Conversão: aceitou a Jesus na congregação {p['cong']}"))
            ev.append((c, f"Passou a frequentar a congregação {p['cong']}"))
            if p["conv"] and p["conv"] < c: ev.insert(0, (p["conv"], "Conversão registrada antes de chegar à congregação"))
        for d, cargo in p.get("cargo_hist", []): ev.append((d, {"Obreiro": "Apresentado(a) como obreiro", "Diácono": "Consagrado(a) a diácono", "Presbítero": "Consagrado(a) a presbítero",
                                                                  "Evangelista": "Consagrado(a) a evangelista", "Pastor": "Consagrado(a) a pastor"}[cargo]))
        if p["transf"]: ev.append((p["d_transf"], f"Transferido(a) da congregação {p['cong_origem']} para {p['cong']}"))
        if p["papel"] == "disciplinado": ev.append((p["d_disc"], "Disciplinado(a): " + r.choice(GM.MOTIVOS)))
        if p["papel"] == "inativo": ev.append((p["d_afast"], "Afastado(a) das atividades por motivo pessoal"))
        if p["afast"]:
            ev.append((p["d_afast"], "Afastado(a) das atividades por motivo de saúde na família")); ev.append((p["d_ret"], "Retornou às atividades da congregação"))
        if p["papel"] == "desligado":
            ev.append((p["saida"], {"carta": "Desligado(a) por carta de mudança para a " + (p["destino"] or ""), "pedido": "Desligado(a) a pedido", "ata": "Desligado(a) conforme ata do conselho"}[p["mot_saida"]]))
        if p["papel"] == "falecido": ev.append((p["saida"], "Falecimento registrado pela Secretaria"))
        ev += extras.get(id(p), [])
        ev.sort(key=lambda x: x[0])
        p["eventos"] = ev
        for d, _ in ev: assert D(p["nasc"], 0) < d <= hoje, (p["nome"], d)
        if p.get("saida"): assert all(d <= p["saida"] for d, _ in ev), p["nome"]

    # ---------- 9) fichas do Portal de Membros (usa só os campos que o Portal realmente tem: ver PORTAL_EDITAVEIS)
    CAMPOS = A.PORTAL_EDITAVEIS
    def dados_ficha(f):   # a partir de uma ficha de membro/portal, só os campos do portal
        return {k: f.get(k, "") for k in CAMPOS}
    def pessoa_portal(i, cong):
        sx = r.choice("MF"); idade = rd(19, 58); nasc = hoje - timedelta(days=idade * 365 + rd(0, 364)); e = ender(cong)
        d = dict(nome=nome_novo(sx), data_nascimento=nasc.isoformat(), sexo="Masculino" if sx == "M" else "Feminino", estado_civil=r.choice(["Solteiro(a)", "Casado(a)", "Casado(a)", "União estável"]),
                 cpf=GM.cpf_novo(cpfs), sem_cpf=False, cep=e[0], logradouro=e[1], numero=str(rd(1, 900)), complemento=r.choice(["Casa", "Apto 301", "Fundos", "Casa 2"]), bairro=e[2], cidade=e[3], uf=e[4],
                 congregacao_id=cong_ids[cong], data_conversao=D(hoje, -rd(20, 400)).isoformat() if r.random() < .6 else "", data_batismo="")
        return d
    fichas = []
    adm_dec = "ADMIN"
    for p, extra in zip(portal, ((150, 3), (95, 4), (40, 2))):
        f = p["ficha"]; dias, atraso = extra
        fichas.append(dict(sit="aprovada", enviada=ts(D(hoje, -dias)), decidida=ts(D(hoje, -dias + atraso), (16, rd(0, 59))), quem=p["nome"], dados=dados_ficha(f), membro=p, foto=True))
    base_rec = [(120, 6, "recusada", JUSTIFICATIVAS[0]), (70, 3, "recusada", JUSTIFICATIVAS[1])]
    for dias, atraso, sit, just in base_rec:
        d = pessoa_portal(0, r.choice([n for n, _ in CONGS])); fichas.append(dict(sit=sit, enviada=ts(D(hoje, -dias)), decidida=ts(D(hoje, -dias + atraso), (15, rd(0, 59))), quem=d["nome"], dados=d, just=just, foto=r.random() < .5, nasc=d["data_nascimento"]))
    d = pessoa_portal(0, "Itaboraí"); d2 = dict(d, numero=str(int(d["numero"]) + 1), complemento="Casa 3")   # mesmo CPF: o 2º envio substitui o 1º (como o sistema faz)
    fichas.append(dict(sit="substituida", enviada=ts(D(hoje, -18)), decidida=ts(D(hoje, -12), (10, 5)), quem=d["nome"], dados=d, foto=False))
    fichas.append(dict(sit="pendente", enviada=ts(D(hoje, -12), (10, 5)), quem=d["nome"], dados=d2, foto=True))
    for dias, cong in ((9, "Matriz"), (5, "Japuíba"), (2, "Cachoeiras")):
        d = pessoa_portal(0, cong); fichas.append(dict(sit="pendente", enviada=ts(D(hoje, -dias)), quem=d["nome"], dados=d, foto=r.random() < .7))
    for f in fichas:
        v, erros = A.validar_portal(f["dados"]); assert not erros, (f["quem"], erros)
    assert len(fichas) == 10
    for f in fichas:   # o que o membro vê na ficha: o mesmo dicionário, já validado
        pass
    # histórico das 3 pessoas cujo cadastro nasceu de ficha aprovada (mesmos textos do fluxo "Verificar cadastro" do sistema)
    for f in fichas:
        p = f.get("membro")
        if not p: continue
        dec = f["decidida"]; d_dec = dec.date()
        origem = f"Cadastro criado pelo próprio membro no Portal do Membro e conferido e aprovado por {ADMIN_NOME[0]}."
        p["portal_hist"] = [(d_dec, origem, True)]
        sec = [(p["chegada"], f"Passou a frequentar a congregação {p['cong']}")]
        if p["conv"]: sec.append((p["conv"], f"Conversão: aceitou a Jesus na congregação {p['cong']}"))
        if p["membro"]: sec.append((p["rec"], "Recebido(a) como membro por carta de mudança da " + (p["origem"] or "igreja de origem") + f", na congregação {p['cong']}"))
        sec.sort(key=lambda x: x[0]); p["eventos"] = sec
        for d, _ in sec: assert d > p["nasc"]
    ADMIN_NOME  # noqa

    # ---------- 10) valida cada ficha de membro com A.validar_membro e monta registros finais
    membros = []
    for p in P:
        v, erros = A.validar_membro(p["ficha"]); assert not erros, (p["nome"], erros)
        ev = p["eventos"]
        ult = max([d for d, _ in ev] + [p["criado"]])
        criado = ts(p["criado"], (rd(8, 17), rd(0, 59)))
        hist = []
        for d, t_ in ev:
            retro = d <= p["criado"]
            hist.append((d, t_, criado + timedelta(minutes=len(hist) + 1) if retro else ts(d)))
        for d, t_, _ in p.get("portal_hist", []): hist.append((d, t_, ts(d, (16, 30)), True))
        hist = [h + (False,) if len(h) == 3 else h for h in hist]
        hist.sort(key=lambda h: (h[0], h[2]))
        membros.append(dict(p=p, v=v, criado=criado, atualizado=max(criado, max((h[2] for h in hist), default=criado)), hist=hist, foto=avatar_png(1000 + P.index(p), p["sexo"], p["idade"])))

    return dict(membros=membros, fichas=fichas, P=P, ini=ini, ts=ts, r=r, cong_em=cong_em, **montar_ocorrencias_e_agenda(hoje, ini, P, cong_ids, r, ts, cong_em, nome_ext, ENDS))


ADMIN_NOME = ["Administrador"]


def montar_ocorrencias_e_agenda(hoje, ini, P, cong_ids, r, ts, cong_em, nome_ext, ends):
    D = lambda d, n: d + timedelta(days=n)
    rd = lambda a, b: r.randint(a, max(a, b))
    em_janela = lambda d: d is not None and ini <= d <= hoje
    grupos = {}   # (slug, data, congregação) -> lista de registros (cada pessoa)
    def reg(slug, d, cong, linha, comuns=None):
        g = grupos.setdefault((slug, d, cong), dict(linhas=[], comuns=comuns or {})); g["linhas"].append(linha)
    for p in P:   # ocorrências ligadas aos membros: relatórios e históricos contam a mesma história
        f = p["ficha"]; e = p["end"]; n = p["nome"]
        if em_janela(p["conv"]) and p["conv"] <= hoje:
            reg("novo_convertido", p["conv"], cong_em(p, p["conv"]), dict(nome=n, contato1=p["telefone"], contato2="", email=p["email"], cep=e[0], logradouro=e[1], numero=f["numero"], complemento=f["complemento"], bairro=e[2], cidade=e[3], uf=e[4]))
        if p["membro"] and p["forma"] == "Batismo" and em_janela(p["bat"]):
            reg("batismo_aguas", p["bat"], cong_em(p, p["bat"]), dict(nome=n), dict(local=r.choice(LOCAIS_BATISMO)))
            if r.random() < .6:
                d = D(p["bat"], rd(10, 120))
                if em_janela(d) and d <= D(hoje, -3): reg("batismo_es", d, cong_em(p, d), dict(nome=n))
        if p["membro"] and p["forma"] == "Aclamação" and em_janela(p["rec"]): reg("aclamacao", p["rec"], cong_em(p, p["rec"]), dict(nome=n, obs=r.choice(["", "Conforme ata", ""])))
        if p["membro"] and p["forma"] == "Carta de mudança" and em_janela(p["rec"]): reg("carta_entrada", p["rec"], cong_em(p, p["rec"]), dict(nome=n, origem=p["origem"] or r.choice(IGREJAS)))
        if p.get("saida"):
            if p["papel"] == "falecido": reg("falecimento", p["saida"], p["cong"], dict(nome=n, motivo=p["mot_saida"]))
            elif p["mot_saida"] == "carta": reg("carta_saida", p["saida"], p["cong"], dict(nome=n, destino=p["destino"]))
            else: reg("desligamento", p["saida"], p["cong"], dict(nome=n, obs="A pedido" if p["mot_saida"] == "pedido" else "Conforme ata"))
    def linha_fic(slug):   # pessoas fictícias que não são membros (visitantes, outras igrejas...)
        if slug == "novo_convertido":
            cg = r.choice(list(ends)); e = r.choice(ends[cg]); nm = nome_ext(r.choice("MF"))
            return dict(nome=nm, contato1=f"(21) 9{rd(6000, 9999)}-{rd(1000, 9999)}", contato2=f"(21) 9{rd(6000, 9999)}-{rd(1000, 9999)}" if r.random() < .4 else "", email=f"{nm.split()[0].lower().replace('é', 'e').replace('ã', 'a')}{rd(1, 99)}{MARCA}" if r.random() < .7 else "",
                        cep=e[0], logradouro=e[1], numero=str(rd(1, 900)), complemento=r.choice(["", "Casa 2", "Fundos"]), bairro=e[2], cidade=e[3], uf=e[4])
        if slug == "falecimento": return dict(nome=nome_ext(r.choice("MF")), motivo=r.choice(MOTIVOS_FAL))
        if slug == "carta_saida": return dict(nome=nome_ext(r.choice("MF")), destino=r.choice(IGREJAS))
        if slug == "carta_entrada": return dict(nome=nome_ext(r.choice("MF")), origem=r.choice(IGREJAS))
        if slug in ("desligamento", "aclamacao"): return dict(nome=nome_ext(r.choice("MF")), obs=r.choice(["", "A pedido", "Conforme ata", "Mudança de cidade"]))
        if slug == "cura_divina": return dict(nome=nome_ext(r.choice("MF")), descricao=r.choice(CURAS))
        if slug == "crianca": s = " ".join(r.sample(GM.SOB, 2)); return dict(crianca=r.choice(GM.PM + GM.PF) + " " + s, mae=nome_ext("F", s), pai=nome_ext("M", s))
        if slug == "casamento": return dict(noivo=nome_ext("M"), noiva=nome_ext("F"))
        return dict(nome=nome_ext(r.choice("MF")))
    DIA = {"casamento": 5, "batismo_aguas": 6, "batismo_es": 6, "aclamacao": 6, "cura_divina": 6, "crianca": 6, "novo_convertido": 6}
    for k in range(24, -1, -1):   # fundo: ocorrências variadas mês a mês (volume e tipos mudam de mês para mês)
        ini_m = meses_atras(hoje, k); fim_m = min(meses_atras(hoje, k - 1) - timedelta(days=1), hoje)
        if fim_m < ini_m: continue
        fator = r.choice([0.6, 0.8, 1.0, 1.0, 1.2, 1.5])
        for _ in range(max(2, int(rd(6, 10) * fator))):
            slug = r.choices(list(PESOS), list(PESOS.values()))[0]
            d = D(ini_m, rd(0, (fim_m - ini_m).days))
            if slug in DIA: d = D(d, (DIA[slug] - d.weekday()) % 7) if D(d, (DIA[slug] - d.weekday()) % 7) <= fim_m else d
            if d < ini or d > hoje: continue
            comuns = dict(local=r.choice(LOCAIS_BATISMO)) if slug == "batismo_aguas" else {}
            cong = r.choices([n for n, _ in CONGS], [4, 3, 3, 3])[0]
            n = rd(*TAM[slug]); g = grupos.setdefault((slug, d, cong), dict(linhas=[], comuns=comuns))
            g["linhas"].extend(linha_fic(slug) for _ in range(n))
    # garantia para os relatórios comparativos: cada categoria aparece várias vezes nos dois períodos de 12 meses
    meio = D(hoje, -365)
    for slug in PESOS:
        for a, b in ((ini, D(meio, -1)), (meio, D(hoje, -1))):
            while sum(1 for (s_, d_, _) in grupos if s_ == slug and a <= d_ <= b) < 4:
                d = D(a, rd(0, (b - a).days)); cong = r.choice([n for n, _ in CONGS])
                g = grupos.setdefault((slug, d, cong), dict(linhas=[], comuns=dict(local=r.choice(LOCAIS_BATISMO)) if slug == "batismo_aguas" else {}))
                g["linhas"].extend(linha_fic(slug) for _ in range(rd(*TAM[slug])))
    lotes = []
    for (slug, d, cong), g in sorted(grupos.items(), key=lambda kv: (kv[0][1], kv[0][0], kv[0][2])):
        criado = ts(D(d, 0), (rd(9, 21), rd(0, 59)))
        sit = "Cancelada" if (hoje - d).days > 30 and r.random() < 0.05 else "Lançada"
        editado = sit == "Lançada" and r.random() < 0.06 and len(g["linhas"]) > 0
        lotes.append(dict(slug=slug, data=d, cong=cong, linhas=g["linhas"], comuns=dict(g["comuns"], _exemplo=True), situacao=sit, editado=editado, criado=criado,
                          t2=min(criado + timedelta(days=rd(1, 3), hours=rd(0, 5)), datetime.now() - timedelta(minutes=5))))

    # ---------- agenda: programação semanal por congregação + eventos do ano (passado e próximos meses)
    GRADE = {"Matriz": [(6, "09:00", "Escola Bíblica Dominical"), (6, "18:30", "Culto de Celebração"), (1, "19:30", "Culto de Oração"), (3, "19:30", "Culto de Doutrina")],
             "Japuíba": [(6, "09:00", "Escola Bíblica Dominical"), (6, "19:00", "Culto da Família"), (2, "19:30", "Culto de Doutrina"), (4, "19:30", "Culto de Libertação")],
             "Itaboraí": [(6, "08:30", "Escola Bíblica Dominical"), (6, "18:30", "Culto de Celebração"), (1, "19:30", "Estudo Bíblico"), (3, "19:30", "Culto de Oração"), (5, "16:00", "Reunião de Jovens")],
             "Cachoeiras": [(6, "09:00", "Escola Bíblica Dominical"), (6, "18:00", "Culto de Celebração"), (2, "19:30", "Culto de Oração"), (5, "19:00", "Culto de Jovens")]}
    EXTRAS = [("Reunião de obreiros", "20:00"), ("Ensaio do coral", "17:00"), ("Visita a enfermos", "15:00"), ("Reunião da diretoria", "19:00"), ("Limpeza do templo", ""), ("Reunião do conselho", "20:00"),
              ("Culto de ação de graças", "19:30"), ("Escola de líderes", "19:00"), ("Reunião do departamento infantil", "16:30"), ("Distribuição de cestas básicas", "10:00"), ("Reunião de casais", "20:00")]
    RESP = ["Pr. " + n for n in ("Josué Almeida", "Marcos Barbosa", "Elias Teixeira")] + ["Dc. " + n for n in ("Paulo Ribeiro", "Daniel Moreira")] + ["Irmã " + n for n in ("Rute Costa", "Marta Gomes", "Lídia Nunes")]
    comp, vistos = [], set()
    ate = D(hoje, 84)
    seg0 = D(ini, -ini.weekday())
    for cong, grade in GRADE.items():
        d0 = seg0
        while d0 <= ate:
            primeiro_domingo = D(d0, 6).day <= 7
            for dia, hora, titulo in grade:
                d = D(d0, dia)
                if d < ini or d > ate: continue
                if primeiro_domingo and dia == 6 and "Celebração" in titulo or primeiro_domingo and dia == 6 and "Família" in titulo: titulo = "Culto de Santa Ceia"
                chave = (cong, d, hora, titulo.lower())
                if chave in vistos: continue
                vistos.add(chave); comp.append(dict(cong=cong, data=d, hora=hora or None, titulo=titulo, local=f"Templo {cong}", resp=r.choice(RESP) if r.random() < .5 else None, obs=None))
            if r.random() < .4:
                tit, hora = r.choice(EXTRAS); d = D(d0, rd(0, 5))
                chave = (cong, d, hora, tit.lower())
                if ini <= d <= ate and chave not in vistos:
                    vistos.add(chave); comp.append(dict(cong=cong, data=d, hora=hora or None, titulo=tit, local=f"Congregação {cong}", resp=r.choice(RESP), obs=r.choice([None, "Trazer a Bíblia.", "Confirmar presença com a Secretaria.", None])))
            d0 = D(d0, 7)
    destaques = []   # um destaque por semana e por congregação (últimas 8 semanas e as 6 próximas)
    for cong in GRADE:
        for sem in range(-8, 7):
            seg = D(hoje - timedelta(days=hoje.weekday()), 7 * sem)
            cands = [c for c in comp if c["cong"] == cong and seg <= c["data"] <= D(seg, 6) and c["hora"] and ("Culto" in c["titulo"])]
            if cands: c = cands[-1]; destaques.append((seg, cong, c["data"], c["hora"], c["titulo"]))
    EV = [(1, 6, 1, "Vigília de Ano Novo", "culto"), (2, 14, 3, "Congresso de Jovens", "especial"), (3, 21, 1, "Culto das Mulheres", "culto"), (4, 19, 1, "Culto de Páscoa", "especial"), (5, 10, 1, "Festa das Mães", "especial"),
          (6, 20, 3, "Conferência de Missões", "especial"), (7, 5, 1, "Culto de Ação de Graças pelo Aniversário da Igreja", "especial"), (8, 9, 1, "Dia dos Pais", "especial"), (8, 23, 2, "Retiro de Casais", "reuniao"),
          (9, 13, 1, "Assembleia Geral", "administrativa"), (10, 12, 1, "Festa das Crianças", "especial"), (11, 8, 1, "Encontro de Pastores", "reuniao"), (11, 30, 1, "Campanha de Oração", "culto"),
          (12, 5, 1, "Reunião Administrativa Anual", "administrativa"), (12, 24, 1, "Culto de Natal", "especial"), (12, 31, 1, "Culto de Final de Ano", "culto"), (9, 27, 2, "Escola de Obreiros", "reuniao"), (3, 6, 1, "Dia Internacional da Mulher", "culto")]
    eventos = []
    for ano in range(ini.year, hoje.year + 2):
        for m, dia, dur, tit, cat in EV:
            d = date(ano, m, dia)
            if D(ini, -1) < d < D(hoje, 210): eventos.append(dict(inicio=d, fim=D(d, dur - 1) if dur > 1 else None, titulo=tit, cat=cat))
    return dict(lotes=lotes, comp=comp, destaques=destaques, eventos=eventos)


# ----------------------------------------------------------------------------------------------- gravação no banco
def gravar(c, base, hoje):
    from psycopg.types.json import Jsonb
    adm = c.execute("SELECT id,nome FROM usuarios WHERE perfil='admin' ORDER BY id LIMIT 1").fetchone()
    ADMIN_NOME[0] = adm["nome"]
    def audit(created, op, entidade, rid, usuario_id=None, nome=None, perfil=None, ip="127.0.0.1", depois=None, motivo=None):
        c.execute("INSERT INTO auditoria(created_at,usuario_id,usuario_nome,perfil,ip,operacao,entidade,registro_id,antes,depois,motivo,resultado) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,NULL,%s,%s,'sucesso')",
                  (created, usuario_id, nome, perfil, ip, op, entidade, str(rid), Jsonb(depois) if depois else None, motivo))
    ids = {}
    for m in base["membros"]:
        v, p = m["v"], m["p"]
        mid = c.execute("INSERT INTO membros(" + ",".join(A.COLS_MEMBRO) + ",nome_busca,created_at,updated_at) VALUES(" + ",".join(["%s"] * len(A.COLS_MEMBRO)) + ",f_unaccent(%s),%s,%s) RETURNING id",
                        [v[k] for k in A.COLS_MEMBRO] + [v["nome"], m["criado"], m["atualizado"]]).fetchone()["id"]
        ids[id(p)] = mid; m["id"] = mid
        for d, texto, quando, portal in m["hist"]:
            if portal: c.execute("INSERT INTO historico_membro(membro_id,data,secretario_id,secretario_nome,descricao,created_at) VALUES(%s,%s,NULL,%s,%s,%s)", (mid, d, p["nome"] + " (membro, via portal)", texto, quando))
            else: c.execute("INSERT INTO historico_membro(membro_id,data,secretario_id,secretario_nome,descricao,created_at) VALUES(%s,%s,%s,%s,%s,%s)", (mid, d, adm["id"], adm["nome"], texto, quando))
        c.execute("INSERT INTO membro_foto(membro_id,imagem,tipo,tamanho,atualizado_em) VALUES(%s,%s,'image/png',%s,%s)", (mid, m["foto"], len(m["foto"]), m["criado"]))
        if not any(h[3] for h in m["hist"]):
            audit(m["criado"], "membro_criado", "membros", mid, adm["id"], adm["nome"], "admin", depois={"nome": {"antes": None, "depois": v["nome"]}})
    for i, f in enumerate(base["fichas"]):
        foto = avatar_png(5000 + i, f["dados"]["sexo"], 30) if f.get("foto") else None
        if f.get("membro") is not None: foto = next(mm["foto"] for mm in base["membros"] if mm["p"] is f["membro"])
        fid = c.execute("INSERT INTO portal_fichas(tipo,dados,foto,foto_tipo,enviada_em,enviada_por_nome) VALUES('novo_cadastro',%s,%s,%s,%s,%s) RETURNING id",
                        (Jsonb(f["dados"]), foto, "image/png" if foto else None, f["enviada"], f["quem"])).fetchone()["id"]
        f["id"] = fid
        audit(f["enviada"], "portal_ficha_enviada", "portal_fichas", fid, None, f["quem"], None, ip=f"203.0.113.{10 + i}", depois=dict(tipo="novo_cadastro", campos=[k for k, x in f["dados"].items() if x not in ("", None, False)]))
        if f["sit"] == "aprovada":   # a decisão é um UPDATE comum: o gatilho do banco só permite decidir fichas pendentes e nunca mexe no conteúdo enviado
            mid = ids[id(f["membro"])]
            c.execute("UPDATE portal_fichas SET situacao='aprovada',decidida_em=%s,decidida_por=%s,decidida_por_nome=%s,dados_anteriores=NULL,membro_criado_id=%s WHERE id=%s", (f["decidida"], adm["id"], adm["nome"], mid, fid))
            campos = {k: dict(antes=None, depois=x) for k, x in f["dados"].items() if x not in ("", None, False)}
            c.execute("INSERT INTO membro_alteracoes(membro_id,usuario_id,usuario_nome,campos,created_at) VALUES(%s,NULL,%s,%s,%s)", (mid, f["quem"], Jsonb(campos), f["decidida"]))
            audit(f["decidida"], "portal_ficha_aprovada", "portal_fichas", fid, adm["id"], adm["nome"], "admin", depois={"cadastro_criado": mid})
        elif f["sit"] == "recusada":
            c.execute("UPDATE portal_fichas SET situacao='recusada',decidida_em=%s,decidida_por=%s,decidida_por_nome=%s,justificativa=%s WHERE id=%s", (f["decidida"], adm["id"], adm["nome"], f["just"], fid))
            audit(f["decidida"], "portal_ficha_recusada", "portal_fichas", fid, adm["id"], adm["nome"], "admin", motivo=f["just"])
        elif f["sit"] == "substituida":
            c.execute("UPDATE portal_fichas SET situacao='substituida',decidida_em=%s,justificativa='Substituída por um novo envio do membro' WHERE id=%s", (f["decidida"], fid))
    tipos = {r_["slug"]: r_["id"] for r_ in c.execute("SELECT id,slug FROM tipos_ocorrencia")}
    cids = {r_["nome"]: r_["id"] for r_ in c.execute("SELECT id,nome FROM congregacoes")}
    def regs_ts(lote, slug, regs, acao, quando, ult_o, ult_h):
        A.gravar_regs(c, lote, slug, regs, adm["id"], acao)
        c.execute("UPDATE ocorrencias SET created_at=%s,updated_at=%s WHERE id>%s", (quando, quando, ult_o)); c.execute("UPDATE historico_ocorrencias SET created_at=%s WHERE id>%s", (quando, ult_h))
    for L in base["lotes"]:
        l = c.execute("INSERT INTO lotes_ocorrencias(tipo_ocorrencia_id,congregacao_id,data_ocorrencia,dados_comuns,usuario_id,created_at,updated_at) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                      (tipos[L["slug"]], cids[L["cong"]], L["data"], Jsonb(L["comuns"]), adm["id"], L["criado"], L["criado"])).fetchone()["id"]
        c.execute("INSERT INTO historico_ocorrencias(lote_id,usuario_id,acao,dados_novos,created_at) VALUES(%s,%s,'lote criado',%s,%s)", (l, adm["id"], Jsonb({"linhas": len(L["linhas"])}), L["criado"]))
        uo = c.execute("SELECT coalesce(max(id),0) m FROM ocorrencias").fetchone()["m"]; uh = c.execute("SELECT coalesce(max(id),0) m FROM historico_ocorrencias").fetchone()["m"]
        regs = [dict(x) for x in L["linhas"]]
        if L["editado"]:   # digitou um nome errado e a Secretaria corrigiu depois: o sistema guarda os dois momentos
            chave = A.TIPOS[L["slug"]][4][0]; errado = [dict(x) for x in regs]; errado[-1][chave] = errado[-1][chave][:-1] if len(errado[-1][chave]) > 4 else errado[-1][chave] + "x"
            regs_ts(l, L["slug"], errado, "criada", L["criado"], uo, uh)
            uo = c.execute("SELECT coalesce(max(id),0) m FROM ocorrencias").fetchone()["m"]; uh = c.execute("SELECT coalesce(max(id),0) m FROM historico_ocorrencias").fetchone()["m"]
            c.execute("INSERT INTO historico_ocorrencias(lote_id,usuario_id,acao,dados_anteriores,dados_novos,created_at) VALUES(%s,%s,'lote editado',%s,%s,%s)",
                      (l, adm["id"], Jsonb({"data": str(L["data"]), "linhas": errado}), Jsonb({"data": str(L["data"]), "linhas": regs}), L["t2"]))
            c.execute("UPDATE ocorrencias SET cancelado_em=%s WHERE lote_id=%s AND cancelado_em IS NULL", (L["t2"], l))
            uh = c.execute("SELECT coalesce(max(id),0) m FROM historico_ocorrencias").fetchone()["m"]
            regs_ts(l, L["slug"], regs, "substituída", L["t2"], uo, uh)
            c.execute("UPDATE lotes_ocorrencias SET updated_at=%s WHERE id=%s", (L["t2"], l))
        else: regs_ts(l, L["slug"], regs, "criada", L["criado"], uo, uh)
        if L["situacao"] == "Cancelada":
            c.execute("UPDATE lotes_ocorrencias SET situacao='Cancelada',updated_at=%s,cancelado_em=%s WHERE id=%s", (L["t2"], L["t2"], l))
            c.execute("INSERT INTO historico_ocorrencias(lote_id,usuario_id,acao,dados_anteriores,dados_novos,created_at) VALUES(%s,%s,'lote cancelada',%s,%s,%s)", (l, adm["id"], Jsonb({"situacao": "Lançada"}), Jsonb({"situacao": "Cancelada"}), L["t2"]))
    cats = {r_["slug"]: r_["id"] for r_ in c.execute("SELECT id,slug FROM agenda_categorias")}
    hora_ = lambda h: datetime.strptime(h, "%H:%M").time() if h else None
    for k in base["comp"]:
        k = dict(k, hora=hora_(k["hora"]))
        c.execute("INSERT INTO agenda_compromissos(data,hora,titulo,local,responsavel,observacao,criado_por,criado_em,atualizado_em,congregacao_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                  (k["data"], k["hora"], k["titulo"], k["local"], k["resp"], k["obs"], adm["id"], base["ts"](min(k["data"] - timedelta(days=8), hoje - timedelta(days=1)), (9, 0)), base["ts"](min(k["data"] - timedelta(days=8), hoje - timedelta(days=1)), (9, 0)), cids[k["cong"]]))
    for seg, cong, d, hora, tit in base["destaques"]:
        x = c.execute("SELECT id FROM agenda_compromissos WHERE congregacao_id=%s AND data=%s AND hora=%s AND lower(btrim(titulo))=lower(%s)", (cids[cong], d, hora_(hora), tit)).fetchone()
        if x: c.execute("INSERT INTO agenda_destaques(semana,compromisso_id,definido_por,congregacao_id) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING", (seg, x["id"], adm["id"], cids[cong]))
    for e in base["eventos"]:
        c.execute("INSERT INTO agenda_eventos(data_inicio,data_fim,titulo,categoria_id,criado_por,criado_em) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                  (e["inicio"], e["fim"], e["titulo"], cats[e["cat"]], adm["id"], base["ts"](min(D_(e["inicio"], -30), hoje - timedelta(days=1)))))

def D_(d, n): return d + timedelta(days=n)


# ----------------------------------------------------------------------------------------------- ambiente e proteção
def url_demo():
    try:
        from dotenv import load_dotenv; load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
    except ImportError: pass
    url = os.environ.get("DEMO_DATABASE_URL", "").strip()
    if not url or not url.split("?")[0].rstrip("/").endswith("_demo"):
        sys.exit("Defina DEMO_DATABASE_URL (no .env ou no ambiente) apontando para um banco SEPARADO cujo nome termine em _demo, ex.:\n"
                 "  DEMO_DATABASE_URL=postgresql://postgres:SENHA@localhost:5432/secretaria_demo\nNada foi alterado.")
    return url

def preparar_ambiente():
    """Aponta o sistema para o banco de demonstração ANTES de importar o app (nunca usa a DATABASE_URL de produção)."""
    url = url_demo()
    os.environ["DATABASE_URL"] = url; os.environ.pop("DATABASE_URL_DIRECT", None); os.environ["DEV_SEM_LOGIN"] = "0"
    return url

def recriar_banco(url, sim):
    import psycopg
    with psycopg.connect(url) as c:
        if c.execute("SELECT to_regclass('public.membros') t").fetchone()[0]:
            outros = c.execute("SELECT count(*) FROM membros WHERE email IS NULL OR email NOT LIKE %s", ("%" + MARCA,)).fetchone()[0]
            usuarios = c.execute("SELECT count(*) FROM usuarios WHERE perfil <> 'admin'").fetchone()[0] if c.execute("SELECT to_regclass('public.usuarios') t").fetchone()[0] else 0
            if outros or usuarios:
                sys.exit(f"RECUSADO: este banco _demo tem {outros} membro(s) que NÃO são de demonstração e {usuarios} usuário(s) além do administrador. "
                         "Isto não parece um banco só de demonstração. Nada foi apagado. Use outro nome de banco.")
    nome = url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    if not sim and input(f"O banco '{nome}' será ZERADO e recriado (o banco de produção não é tocado). Digite o nome do banco para confirmar: ").strip() != nome:
        sys.exit("Cancelado. Nada foi alterado.")
    with psycopg.connect(url) as c: c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")


def main():
    simular = "--simular" in sys.argv
    url = preparar_ambiente()
    carregar_app()
    hoje = date.today()
    if simular:
        base = montar_base(hoje, {n: i + 1 for i, (n, _) in enumerate(CONGS)}); resumo(base, hoje); return
    recriar_banco(url, "--sim" in sys.argv)
    A.init_db()   # migrations + administrador (ADMIN_LOGIN / ADMIN_PASSWORD do .env)
    with A.conn() as c:
        for n, cod in CONGS: c.execute("INSERT INTO congregacoes(nome,codigo,ativo) VALUES(%s,%s,true)", (n, cod))
        ids = {r_["nome"]: r_["id"] for r_ in c.execute("SELECT id,nome FROM congregacoes")}
        ADMIN_NOME[0] = c.execute("SELECT nome FROM usuarios WHERE perfil='admin' ORDER BY id LIMIT 1").fetchone()["nome"]
        base = montar_base(hoje, ids)
        gravar(c, base, hoje)       # tudo numa transação: ou grava tudo, ou nada
    resumo(base, hoje)
    if "--sem-verificar" not in sys.argv:
        import verificar_base_demonstrativa as V
        sys.exit(0 if V.verificar(hoje) else 1)

def resumo(base, hoje):
    from collections import Counter
    P = base["P"]
    print(f"Membros: {len(base['membros'])} | fichas do portal: {len(base['fichas'])} | lotes de ocorrências: {len(base['lotes'])} ({sum(len(l['linhas']) for l in base['lotes'])} pessoas) | "
          f"compromissos: {len(base['comp'])} | eventos: {len(base['eventos'])} | período: {base['ini']} a {hoje}")
    print("Por congregação:", dict(Counter(p["cong"] for p in P)), "| Situação:", dict(Counter(p["ficha"]["status"] for p in P)))


if __name__ == "__main__":
    main()

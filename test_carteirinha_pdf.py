"""Testes SEM banco do gerador de PDF das carteirinhas (frente e verso, identificação correta, foto, textos longos).
Precisa só do reportlab (já em requirements.txt)."""
import io, re, sys
import carteirinha_pdf as C

res = []
def t(nome, cond): res.append(bool(cond)); print(("OK   " if cond else "FALHA"), nome)

import datetime
def membro(i, nome, num, cargo="Membro", cong="Central", **k): return dict(id=i, nome=nome, numero_identificacao=num, cargo=cargo, congregacao=cong, **k)
def paginas(pdf): return len(re.findall(rb"/Type /Page\b", pdf))
_TEXTOS = {}   # as fontes da arte ficam embutidas (subconjunto), então o texto é conferido pelo registro do próprio gerador
_montar = C.montar_pdf
def _montar_registrando(*a, **k):
    reg = []; pdf, n = _montar(*a, registro=reg, **k); _TEXTOS[id(pdf)] = (pdf, reg); return pdf, n
C.montar_pdf = _montar_registrando
def textos(pdf): return _TEXTOS[id(pdf)][1]

itens = [membro(1, "João da Silva", "0121"), membro(2, "Paulo Santos", "A-12/B", "Pastor", "Norte"), membro(3, "Ana Ferreira", "0124", "Presbítero", None)]
pdf, n = C.montar_pdf(itens, titulo="Carteirinhas_2026_001", comprimir=False)
t("é um PDF válido", pdf[:5] == b"%PDF-" and pdf.rstrip().endswith(b"%%EOF"))
t("um único arquivo: frente e verso de cada pessoa = 2 páginas por membro (3 membros = 6 páginas)", n == 6 and paginas(pdf) == 6)
t("tamanho da página = medidas da arte original, 90 x 61,3 mm", re.search(rb"/MediaBox \[ 0 0 255\.1\d* 173\.7\d* \]", pdf) is not None)
t("título do documento é o nome do arquivo", b"Carteirinhas_2026_001" in pdf)
tx = textos(pdf)
t("cada frente traz o número oficial com o prefixo do modelo (ADE - 0121; zeros preservados)", all(v in tx for v in ("ADE - 0121", "ADE - A-12/B", "ADE - 0124")))
t("cada frente traz o nome e o cargo do membro certo", all(v in tx for v in ("João da Silva", "Paulo Santos", "Ana Ferreira", "Pastor", "Presbítero")))
t("frente no modelo: título, rótulos e endereço da igreja", all(v in tx for v in ("CARTÃO DE MEMBRO", "Nome:", "Filiação:", "Cargo Eclesiástico:", "Data de Nascimento:", "Data de Batismo:", "EMISSÃO", "AV. SENADOR DOUTEL DE ANDRADE, 522", "EXPANSÃO B - PAPUCAIA")))
i1, v1, i2 = tx.index("João da Silva"), tx.index("Pr. Antônio Parrini"), tx.index("Paulo Santos")
t("ordem das páginas: frente do 1º, verso do 1º, frente do 2º... (impressão frente e verso)", i1 < v1 < i2)
t("o verso (um por membro) traz avisos, versículo e assinatura do pastor", sum("Pr. Presidente" == x for x in tx) == 3 and sum(x.startswith("-Este cartão é pessoal") for x in tx) == 3 and any("1Pe 2:9" in x for x in tx))
cheio = membro(7, "Uellington Pimentel de Oliveira", "0120", "Evangelista", nome_pai="Hélio de Oliveira", nome_mae="Gilza Pimentel de Oliveira", data_nascimento=datetime.date(1975, 11, 1), data_batismo="1990-10-14")
tc = textos(C.montar_pdf([cheio], cfg=dict(emissao=datetime.date(2025, 1, 21)), comprimir=False)[0])
t("filiação, nascimento, batismo e emissão saem no formato do modelo", all(v in tc for v in ("Hélio de Oliveira", "Gilza Pimentel de Oliveira", "01/11/1975", "14/10/1990", "21-01-2025")))
t("sem pais/datas cadastrados não quebra e mostra '–'", "–" in textos(C.montar_pdf([membro(1, "Sem Dados", "1")], comprimir=False)[0]))
t("sem QR Code (só entra se fizer parte do modelo aprovado)", not any("QR" in x for x in tx))
t("membro sem congregação não quebra a geração e mostra '–'", "–" in tx)
pdf2, n2 = C.montar_pdf([], titulo="x"); t("lote vazio gera PDF sem páginas de membro (a rota nunca chama com lote vazio)", n2 == 0)

# foto: a do cadastro entra reduzida em 4:5 (proporção da moldura da arte); ilegível cai para a moldura "FOTO"
from PIL import Image
im = Image.new("RGB", (800, 500), (30, 90, 200)); b = io.BytesIO(); im.save(b, "PNG")
f = C.foto_para_cartao(b.getvalue()); jim = Image.open(io.BytesIO(f))
t("foto: vira JPEG 400x500 (4:5), pequeno", jim.format == "JPEG" and jim.size == (400, 500) and len(f) < 60000)
t("foto ilegível devolve None (cartão sai com a moldura FOTO)", C.foto_para_cartao(b"isto nao e imagem") is None)
com_foto, _ = C.montar_pdf([membro(1, "João", "1")], lambda mid: f, comprimir=False); sem_foto, _ = C.montar_pdf([membro(1, "João", "1")], comprimir=False)
t("com foto o PDF inclui a foto; sem foto desenha 'FOTO'", com_foto.count(b"/Subtype /Image") > sem_foto.count(b"/Subtype /Image") and "FOTO" in textos(sem_foto) and "FOTO" not in textos(com_foto))

# textos longos nunca estouram nem quebram
longo = membro(9, "Fulano " * 20, "X" * 20, "Evangelista", "Congregação " * 12, nome_pai="Pai " * 40, nome_mae="Mãe " * 40)
pdf3, n3 = C.montar_pdf([longo], comprimir=False)
t3 = textos(pdf3)
t("nome, número, pais e congregação muito longos não quebram a geração (2 páginas)", n3 == 2)
t("nome longo (>2 linhas) é abreviado com reticências, nunca cortado em silêncio", any(x.endswith("…") and x.startswith("Fulano") for x in t3))
t("filiação longa é abreviada com reticências", any(x.startswith("Pai") and x.endswith("…") for x in t3))
ac = textos(C.montar_pdf([membro(1, "Conceição Ávila Ôlive", "1", "Diácono", "Congregação Sul")], comprimir=False)[0])
t("acentos do português saem corretos", "Conceição Ávila Ôlive" in ac and "Diácono" in ac and "Filiação:" in ac and "CARTÃO DE MEMBRO" in ac and "Cargo Eclesiástico:" in ac)
# arte oficial: fundos, logotipos e fontes presentes e usados
import os
for arq in ("carteirinha_fundo_frente.jpg", "carteirinha_fundo_verso.jpg", "carteirinha_logo_frente.png", "carteirinha_logo_verso.png"):
    t(f"arte presente: static/images/{arq}", os.path.isfile(os.path.join(C._IMG, arq)))
t("fontes da arte embutidas (não as fontes padrão do PDF)", all(C._fonte(p).startswith("Cart-") for p in C._FONTES) and b"/FontFile2" in pdf)
t("frente e verso recebem o fundo oficial (imagens no PDF)", pdf.count(b"/Subtype /Image") >= 4)
print(f"\nAprovados: {sum(res)} | Reprovados: {len(res)-sum(res)}"); sys.exit(0 if all(res) else 1)

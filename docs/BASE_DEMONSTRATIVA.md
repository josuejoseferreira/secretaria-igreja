# Base demonstrativa (dados 100% fictícios)

Gera um banco **separado**, só para apresentar o sistema: 4 congregações (Matriz, Japuíba, Itaboraí, Cachoeiras), 100 membros (25 por congregação) com foto, histórico e datas coerentes, 10 fichas do Portal de Membros, ocorrências, agenda e auditoria, distribuídos nos últimos 24 meses a partir do dia da execução.

## Por que um banco separado, e não limpar o atual?
O banco **proíbe** `DELETE` em membros, ocorrências, lotes, congregações e usuários e torna o histórico imutável (migrations 002 e 018). O README já diz que, para limpar dados de exemplo, é preciso recriar o banco. O gerador segue essa regra: não desliga gatilho nenhum, não altera o sistema e **não toca no banco de produção**. Os cadastros de exemplo antigos continuam no banco atual (ou você descarta esse banco inteiro, quando quiser, com `DROP DATABASE`, um ato administrativo seu).

## Passo a passo
1. Crie o banco (uma vez): `psql -U postgres -c "CREATE DATABASE secretaria_demo"`
2. No `.env`, acrescente (o nome do banco **precisa terminar em `_demo`**):
   `DEMO_DATABASE_URL=postgresql://postgres:SUA_SENHA@localhost:5432/secretaria_demo`
   O `.env` precisa ter também `SECRET_KEY` e `ADMIN_PASSWORD` (o administrador da demonstração é criado com eles).
3. Gere e verifique tudo (ambiente virtual ativado): `python gerar_base_demonstrativa.py`
   (pede para digitar o nome do banco; `--sim` dispensa a pergunta; `--simular` só monta e valida os dados na memória, sem gravar).
4. Para apresentar, aponte o sistema para o banco de demonstração: `DATABASE_URL=...secretaria_demo` (no `.env` ou no ambiente) e rode `python app.py`. Depois volte a `DATABASE_URL` normal.
5. Para refazer a demonstração (por exemplo, para as datas voltarem a cobrir os 24 meses até hoje), rode o passo 3 de novo: o banco `_demo` é recriado do zero.

## Salvaguardas
- Recusa rodar se `DEMO_DATABASE_URL` não terminar em `_demo`.
- Recusa zerar um banco `_demo` que contenha membros que **não** sejam de demonstração (e-mail fora de `@exemplo.teste`) ou usuários além do administrador.
- Tudo é gravado numa única transação: ou grava tudo, ou nada.
- Cada ficha passa pelas **mesmas validações do sistema** (`validar_membro`, `validar_portal`) antes de ser gravada.
- Mesma data de execução + mesma semente = mesma base (reprodutível).

## O que é gerado
- **Membros:** todas as faixas etárias, 10 famílias (pais e filhos), estados civis variados, CPF fictício válido, e-mail `@exemplo.teste` (domínio reservado), foto/avatar desenhado (sem pessoas reais), situações Ativo, Congregado, Inativo, Disciplinado, Desligado e Faleceu, cargos (Obreiro a Pastor), recebimento por batismo, carta, aclamação e reconciliação.
- **Histórico:** conversão, batismo, recebimento, apresentação/consagração de cargos, transferência de congregação, afastamento e retorno, desligamento, falecimento, visitas. Sempre em ordem cronológica e coerente com a situação atual.
- **Portal:** 10 fichas (4 pendentes, 3 aprovadas com o cadastro e o histórico correspondentes, 2 recusadas com justificativa, 1 substituída pelo reenvio). O banco só permite decidir ficha pendente: as decisões são `UPDATE` comuns, respeitando o gatilho de proteção.
- **Ocorrências:** as 11 categorias, nas 4 congregações, mês a mês; as ligadas a membros (batismos, cartas, falecimentos, desligamentos…) usam os mesmos nomes e datas do cadastro; há lotes editados e cancelados com histórico.
- **Agenda:** programação semanal de cada congregação (passado e próximas 12 semanas), destaques semanais e eventos do ano.
- **Auditoria:** criação dos membros e andamento das fichas.

## Verificação
`verificar_base_demonstrativa.py` roda sozinho no fim da geração (ou `python verificar_base_demonstrativa.py`). Ele consulta o banco e **abre as telas do sistema de verdade** (login do administrador, dashboard, listas e filtros, 100 fichas e 100 fotos, aniversariantes de cada mês e impressão, comparativo em 4 períodos x 21 descrições e impressão, ocorrências por categoria, agenda semanal/anual/datashow, fichas do portal). Só lê: não aprova nem recusa fichas.
